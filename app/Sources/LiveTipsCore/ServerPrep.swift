import Foundation

// PB-122 (SX3) app-T12, spec 5.2 and decision 7b: preparation through the server for a project kept in M2 or M3.
//
//   1. the app sends the call's context to `retrieve` (mode `prep`),
//   2. the server answers with a selection of objects (a reason and an owner for each),
//   3. the Mac downloads only that selection into the project's workspace folder,
//   4. the existing AI step then runs on the workspace (PrepRunner starts it; nothing here calls a model).
//
// This file is pure and injectable: the gate, the request body, the answer parser and the runner take their network and
// download steps as closures (`Backend`), so CoreChecks drives them with counting fakes. NOT BUILT HERE: the real backend.
// The retrieve call needs the signed-in token (PacenoteAccount, in the app target) and the download needs the core's
// `transfer.download` (encrypted object, manifest entry, `prep` purpose) behind a worker op that does not exist yet.
// Until a backend is set in `ServerPrepBackend.current`, an M2 or M3 preparation says "needs the server" (it never falls
// back to a folder walk, because the folder is not the source of truth any more).
//
// Rules this file keeps:
//   - M1, a project the app does not know and the flag `sx3` off never reach the server: `applies` is false, no call.
//   - Any failure (no backend, server down, a refused or broken answer, one download that fails, a stop) is
//     `.needsServer`; the caller then starts nothing, so there is no partial brief. A previous brief stays as it was.
//   - A preparation during a live call does not call the server (the in-call part of decision 7b is not in the switch
//     release); it keeps working on what is already in the workspace.

public enum ServerPrep {
    /// Whether this preparation goes through the server. False = today's path, no server call at all.
    public static func applies(_ p: Project?, flagOn: Bool, duringCall: Bool) -> Bool {
        !duringCall && WorkspaceService.applies(p, flagOn: flagOn)
    }

    /// The server's id of the project (`project_id`, a UUID): the organization project's id, else the project's store id
    /// when that one is a UUID. nil = this project has no server id yet (the person is asked to wait for the first sync).
    public static func serverProjectID(_ p: Project) -> String? {
        for raw in [p.orgProjectID, p.evidenceUid ?? ""] {
            if let u = UUID(uuidString: raw.trimmingCharacters(in: .whitespaces)) { return u.uuidString.lowercased() }
        }
        return nil
    }

    // MARK: the request

    /// What the app knows about the call (spec 5.2 item 1). Text goes from the person's Mac to the person's own server
    /// over TLS; no AI. Nothing here is logged.
    public struct Context: Equatable {
        public var title: String
        public var date: Date
        public var series: String
        public var attendees: [String]
        public var companies: [String]
        public var terms: [String]
        /// The time window in days before the call (the material of the last days is the most likely to matter).
        public var windowDays: Int
        public init(title: String, date: Date, series: String = "", attendees: [String] = [], companies: [String] = [],
                    terms: [String] = [], windowDays: Int = 14) {
            self.title = title; self.date = date; self.series = series; self.attendees = attendees
            self.companies = companies; self.terms = terms; self.windowDays = windowDays
        }
    }

    static func iso(_ d: Date) -> String {
        let f = ISO8601DateFormatter(); f.formatOptions = [.withInternetDateTime]; f.timeZone = TimeZone(identifier: "UTC")
        return f.string(from: d)
    }

    /// The body of `POST /v1/retrieve` (contract `RetrieveRequest`). Empty lists are left out.
    public static func retrieveBody(projectID: String, call: String?, context c: Context) -> [String: Any] {
        var ctx: [String: Any] = ["title": c.title]
        if !c.series.isEmpty { ctx["series"] = c.series }
        if !c.attendees.isEmpty { ctx["attendees"] = c.attendees }
        if !c.companies.isEmpty { ctx["companies"] = c.companies }
        if !c.terms.isEmpty { ctx["terms"] = c.terms }
        ctx["window"] = ["from": iso(c.date.addingTimeInterval(-Double(max(0, c.windowDays)) * 86_400)), "to": iso(c.date)]
        var o: [String: Any] = ["project_id": projectID, "mode": "prep", "as_of": iso(c.date), "context": ctx]
        if let call, UUID(uuidString: call) != nil { o["call_id"] = call.lowercased() }
        return o
    }

    // MARK: the answer

    public struct Item: Equatable {
        public var objectID: String
        public var rev: Int?
        public var kind: String
        public var reason: String
        public var owner: String
        public var bytes: Int64
    }

    public struct Selection: Equatable {
        public var objects: [Item] = []
        /// The server cut the selection (its own rule, or the `prep_max_mb` cap).
        public var truncated = false
        public var capApplied = false
    }

    /// The `objects` part of a `RetrieveResponse`. nil = not an answer of the contract (no `objects` list, or an object
    /// without a UUID `object_id`): the caller treats it as "needs the server", never as an empty selection. An unknown
    /// extra field is ignored; the graph `items` are not this task's.
    public static func parse(_ data: Data) -> Selection? {
        guard let o = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any], let list = o["objects"] as? [Any] else { return nil }
        var s = Selection()
        for raw in list {
            guard let d = raw as? [String: Any], let id = d["object_id"] as? String, let u = UUID(uuidString: id) else { return nil }
            var bytes: Int64 = 0
            if let n = d["bytes"] as? NSNumber, CFGetTypeID(n) != CFBooleanGetTypeID() { bytes = max(0, n.int64Value) }
            var rev: Int?
            if let n = d["rev"] as? NSNumber, CFGetTypeID(n) != CFBooleanGetTypeID() { rev = n.intValue }
            s.objects.append(Item(objectID: u.uuidString.lowercased(), rev: rev, kind: (d["kind"] as? String) ?? "",
                                  reason: (d["reason"] as? String) ?? "", owner: (d["owner"] as? String) ?? "", bytes: bytes))
        }
        s.truncated = (o["truncated"] as? Bool) ?? false
        s.capApplied = (o["prep_max_mb_applied"] as? Bool) ?? false
        return s
    }

    // MARK: the run

    public enum Failure: String, Equatable {
        case noBackend = "no_backend"        // the worker op is not wired (or the person is signed out)
        case noProjectID = "no_project_id"   // the project has no server id yet
        case retrieve                        // the server did not answer, or refused
        case badAnswer = "bad_answer"        // an answer outside the contract
        case download                        // one object of the selection did not arrive
        case stopped                         // the person pressed Stop
    }

    public enum Fetch: Equatable {
        case ok
        case failed(String)
    }

    /// The two network steps. The real one lives with the engine bridge; checks pass fakes.
    public struct Backend {
        /// `POST /v1/retrieve`; the raw answer. Throws when the server is down or refuses.
        public var retrieve: ([String: Any]) async throws -> Data
        /// Downloads one object of the selection into the project's workspace folder (purpose `prep`).
        public var fetch: (Item, _ projectDir: String) async -> Fetch
        public init(retrieve: @escaping ([String: Any]) async throws -> Data,
                    fetch: @escaping (Item, String) async -> Fetch) {
            self.retrieve = retrieve; self.fetch = fetch
        }
    }

    public enum Outcome: Equatable {
        /// M1, the flag off, a live call or an unknown project: nothing was called, the old path runs.
        case notApplicable
        /// The selection is in the workspace; the AI step may start.
        case ready(Report)
        /// Nothing may start. The text key to show is `ServerPrep.needsServerKey`.
        case needsServer(Failure)
    }

    public struct Report: Equatable {
        public var downloaded = 0
        public var truncated = false
        public var capApplied = false
        public init(downloaded: Int = 0, truncated: Bool = false, capApplied: Bool = false) {
            self.downloaded = downloaded; self.truncated = truncated; self.capApplied = capApplied
        }
    }

    /// The i18n key for every failure (exists in en and uk since app-T3).
    public static let needsServerKey = "workspace.needsServer"

    /// Retrieve, then download the whole selection. All or nothing: the first failure ends the run as `.needsServer`.
    public static func run(project: Project?, flagOn: Bool, duringCall: Bool, context: Context, call: String?,
                           support: String, backend: Backend?, cancelled: () -> Bool = { false }) async -> Outcome {
        guard applies(project, flagOn: flagOn, duringCall: duringCall), let p = project else { return .notApplicable }
        guard let backend else { return .needsServer(.noBackend) }
        guard let pid = serverProjectID(p) else { return .needsServer(.noProjectID) }
        if cancelled() { return .needsServer(.stopped) }
        let answer: Data
        do { answer = try await backend.retrieve(retrieveBody(projectID: pid, call: call, context: context)) }
        catch { return .needsServer(.retrieve) }
        guard let sel = parse(answer) else { return .needsServer(.badAnswer) }
        let dir = WorkspaceService.projectDir(p, support: support)
        var rep = Report(truncated: sel.truncated, capApplied: sel.capApplied)
        for item in sel.objects {
            if cancelled() { return .needsServer(.stopped) }
            guard case .ok = await backend.fetch(item, dir) else { return .needsServer(.download) }
            rep.downloaded += 1
        }
        return .ready(rep)
    }
}

/// Where the real backend is set once the engine bridge has it. Thread-safe; nil until then.
public enum ServerPrepBackend {
    private static let lock = NSLock()
    nonisolated(unsafe) private static var value: ServerPrep.Backend?
    public static var current: ServerPrep.Backend? {
        get { lock.lock(); defer { lock.unlock() }; return value }
        set { lock.lock(); value = newValue; lock.unlock() }
    }
}
