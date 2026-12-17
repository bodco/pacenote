import Foundation

// PB-122 (SX3) app-T12, spec 5.2 and decision 7b: preparation through the server for a project kept in M2 or M3.
//
//   1. the app sends the call's context to `retrieve` (mode `prep`),
//   2. the server answers with a selection of objects (a reason and an owner for each),
//   3. the Mac downloads only that selection into the project's workspace folder,
//   4. the existing AI step then runs on the workspace (PrepRunner starts it; nothing here calls a model).
//
// This file is pure and injectable: the gate, the request body, the answer parser and the runner take their network and
// download steps as closures (`Backend`), so CoreChecks drives them with counting fakes. `liveRetrieve` is the real
// `retrieve` (the signed-in token and the server address come from the app). PB-122-int-M (D8): the real download is the
// worker op `fetch` (`workerFetch`): the object's path comes from `GET /v1/objects/{id}`, the worker lands the file as
// `downloaded` with a fresh `prepared_at` and the upcoming call's key. A backend without `fetch` still says "needs the
// server" for a non-empty selection (`.noDownload`); it never falls back to a folder walk, because the folder is not the
// source of truth any more. `retrieveBody` is the contract's shape; the server route speaks `wireBody` (`liveRetrieveWire`).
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

    /// Whether `PrepRunner.start` runs the server step first: it applies, no model is forced (the model comparison tool
    /// works on what is there) and the step has not run for this request yet.
    public static func goesThroughServer(_ p: Project?, flagOn: Bool, duringCall: Bool, forcedRoute: String?, serverDone: Bool) -> Bool {
        forcedRoute == nil && !serverDone && applies(p, flagOn: flagOn, duringCall: duringCall)
    }

    /// The server's id of the project (`project_id`, a UUID): the organization project's id, else the project's store id
    /// when that one is a UUID. nil = this project has no server id yet (it has not synced; the text is the same
    /// "needs the server" one, a separate text is not in this task).
    /// PB-122-int-M (D5): between the two, the id the resolver (`SX3Service.serverProjectID`) last registered for the slug.
    public static func serverProjectID(_ p: Project) -> String? {
        for raw in [p.orgProjectID, SX3ProjectIDs.shared.id(slug: p.slug) ?? "", p.evidenceUid ?? ""] {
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

    /// Spec 5.2 item 1, "the agenda and sheet terms": the project's glossary (its terms for transcription and
    /// preparation; the Meeting Sheet has no terms field of its own) first, then the agenda parts of the call's context,
    /// split on new lines, commas and semicolons. Each at most 80 characters, each once (case does not matter), at most 50,
    /// so a long agenda never pushes the glossary out.
    public static func terms(agenda: String, glossary: [String]) -> [String] {
        var seen = Set<String>(), out: [String] = []
        let parts = glossary + agenda.components(separatedBy: CharacterSet(charactersIn: ",;\n"))
        for t in parts {
            let s = String(t.trimmingCharacters(in: .whitespacesAndNewlines).prefix(80))
            if !s.isEmpty, seen.insert(s.lowercased()).inserted { out.append(s) }
            if out.count == 50 { break }
        }
        return out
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
        var o: [String: Any] = ["project_id": projectID, "mode": wireMode, "as_of": iso(c.date), "context": ctx]
        if let call, UUID(uuidString: call) != nil { o["call_id"] = call.lowercased() }
        return o
    }

    // MARK: the server route's shape (PB-122-int-M)

    /// The route's mode words (`RetrieveIn.mode`: `prepare | live`). One name everywhere: the contract, the body, the
    /// Python live fallback (`sx3/live_retrieve.py`); `tools/tests/test_sx3_retrieve_mode.py` fails when they drift.
    public static let wireMode = "prepare"
    /// PB-280: the mode of the in-call question the prepared material does not cover (spec 5.3).
    public static let liveMode = "live"
    /// The route's limits (`search_api.py`: MAX_TERMS, MAX_NAME_CHARS, MAX_TERM_CHARS, MAX_TITLE_CHARS).
    static let wireMaxItems = 30, wireMaxName = 100, wireMaxTerm = 200, wireMaxTitle = 300

    /// A text the route accepts: control characters become spaces (one bad item refuses the whole request), at most
    /// `max` characters, and at least one letter, digit or `_`. nil = left out.
    static func wireText(_ v: Any?, max: Int) -> String? {
        guard let s = v as? String else { return nil }
        let cleaned = String(String.UnicodeScalarView(s.unicodeScalars.map { CharacterSet.controlCharacters.contains($0) ? " " : $0 }))
        let t = String(cleaned.trimmingCharacters(in: .whitespaces).prefix(max)).trimmingCharacters(in: .whitespaces)
        guard t.unicodeScalars.contains(where: { CharacterSet.alphanumerics.contains($0) || $0 == "_" }) else { return nil }
        return t
    }

    static func wireList(_ v: [Any], max: Int) -> [String] {
        var seen = Set<String>(), out: [String] = []
        for x in v {
            guard let s = wireText(x, max: max), seen.insert(s.lowercased()).inserted else { continue }
            out.append(s)
            if out.count == wireMaxItems { break }
        }
        return out
    }

    /// The contract body (`retrieveBody`) as the server route takes it (`RetrieveIn`, extra fields refused): the mode
    /// `prepare`, the context fields flat, the companies with the attendees (the route's `entity` reason matches both),
    /// no `call_id` and no `context`. The series goes only as the opaque 64-hex `series_key` of the call sync.
    public static func wireBody(_ b: [String: Any], seriesKey: String?) -> [String: Any] {
        let ctx = b["context"] as? [String: Any] ?? [:]
        var o: [String: Any] = ["mode": wireMode]
        if let p = b["project_id"] as? String { o["project_id"] = p }
        if let a = b["as_of"] as? String { o["as_of"] = a }
        if let t = wireText(ctx["title"], max: wireMaxTitle) { o["title"] = t }
        let names = wireList(((ctx["attendees"] as? [Any]) ?? []) + ((ctx["companies"] as? [Any]) ?? []), max: wireMaxName)
        if !names.isEmpty { o["attendees"] = names }
        let terms = wireList((ctx["terms"] as? [Any]) ?? [], max: wireMaxTerm)
        if !terms.isEmpty { o["terms"] = terms }
        if let w = ctx["window"] as? [String: Any], let f = w["from"] as? String, let t = w["to"] as? String, f < t {
            o["window"] = ["from": f, "to": t]
        }
        if let k = seriesKey, k.range(of: "^[0-9a-f]{64}$", options: .regularExpression) != nil { o["series_key"] = k }
        return o
    }

    /// `POST <base>/v1/retrieve?org_id=<org>` with the wire body; the organization is the one the project's calls go to.
    public static func wireRequest(base: URL, orgID: String, token: String, body: [String: Any]) -> URLRequest? {
        guard UUID(uuidString: orgID) != nil, var r = retrieveRequest(base: base, token: token, body: body), let u = r.url,
              var c = URLComponents(url: u, resolvingAgainstBaseURL: false) else { return nil }
        c.queryItems = [URLQueryItem(name: "org_id", value: orgID.lowercased())]
        r.url = c.url
        return r
    }

    /// The real `retrieve` against the server route: as `liveRetrieve`, with the wire body and the organization.
    public static func liveRetrieveWire(base: URL, orgID: String, seriesKey: String?, token: @escaping () async -> String?,
                                        transport: @escaping (URLRequest) async throws -> (Data, Int)) -> ([String: Any]) async throws -> Data {
        return { body in
            guard let t = await token() else { throw SignedOut() }
            guard let req = wireRequest(base: base, orgID: orgID, token: t, body: wireBody(body, seriesKey: seriesKey)) else { throw Refused(status: 0) }
            let (data, status) = try await transport(req)
            guard status == 200 else { throw Refused(status: status) }
            return data
        }
    }

    // MARK: the answer

    public struct Item: Equatable {
        public var objectID: String
        public var rev: Int?
        public var kind: String
        public var reason: String
        public var owner: String
        public var bytes: Int64
        /// PB-122-int-M: the owner's user id (the route's `owner.user_id`); "" when the answer had only a name.
        public var ownerID: String = ""
        public var callID: String? = nil
    }

    public struct Selection: Equatable {
        public var objects: [Item] = []
        /// The server cut the selection (its own rule, or the `prep_max_mb` cap).
        public var truncated = false
        public var capApplied = false
    }

    /// The `objects` part of a `RetrieveResponse`. nil = not an answer of the contract (no `objects` list, or an object
    /// without a UUID `object_id`): the caller treats it as "needs the server", never as an empty selection. An unknown
    /// extra field is ignored; the graph `items` are not this task's. PB-122-int-M: the server route names the list
    /// `selection` and the owner `{user_id, name}`; both shapes are read.
    public static func parse(_ data: Data) -> Selection? {
        guard let o = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              let list = (o["objects"] as? [Any]) ?? (o["objects"] == nil ? o["selection"] as? [Any] : nil) else { return nil }
        var s = Selection()
        for raw in list {
            guard let d = raw as? [String: Any], let id = d["object_id"] as? String, let u = UUID(uuidString: id) else { return nil }
            var bytes: Int64 = 0
            if let n = d["bytes"] as? NSNumber, CFGetTypeID(n) != CFBooleanGetTypeID() { bytes = max(0, n.int64Value) }
            var rev: Int?
            if let n = d["rev"] as? NSNumber, CFGetTypeID(n) != CFBooleanGetTypeID() { rev = n.intValue }
            let ownerObj = d["owner"] as? [String: Any]
            var item = Item(objectID: u.uuidString.lowercased(), rev: rev, kind: (d["kind"] as? String) ?? "",
                            reason: (d["reason"] as? String) ?? "", owner: (d["owner"] as? String) ?? (ownerObj?["name"] as? String) ?? "",
                            bytes: bytes)
            item.ownerID = ((ownerObj?["user_id"] as? String) ?? "").lowercased()
            item.callID = (d["call_id"] as? String).flatMap { UUID(uuidString: $0) != nil ? $0.lowercased() : nil }
            s.objects.append(item)
        }
        s.truncated = (o["truncated"] as? Bool) ?? false
        s.capApplied = (o["prep_max_mb_applied"] as? Bool) ?? false
        return s
    }

    // MARK: the run

    public enum Failure: String, Equatable {
        case noBackend = "no_backend"        // no backend at all
        case signedOut = "signed_out"        // no Pacenote access token
        case noDownload = "no_download"      // the selection is not empty and the download is not wired yet
        case noProjectID = "no_project_id"   // the project has no server id yet
        case retrieve                        // the server did not answer, or refused
        case badAnswer = "bad_answer"        // an answer outside the contract
        case download                        // one object of the selection did not arrive
        case stopped                         // the person pressed Stop
        case offline                         // PB-122-int-M: the server cannot be reached at all (no network, no host)
    }

    /// PB-122-int-M: the text key for a failure. Offline has its own text (section 5); everything else the app-T3 one.
    public static func failureKey(_ f: Failure) -> String {
        f == .offline ? offlineKey : needsServerKey
    }
    public static let offlineKey = "workspace.needsServer.offline"

    /// The URL errors that mean the server cannot be reached (as opposed to a refusal or a broken answer).
    public static func isOffline(_ e: Error) -> Bool {
        guard let u = e as? URLError else { return false }
        return [.notConnectedToInternet, .networkConnectionLost, .cannotFindHost, .cannotConnectToHost, .dnsLookupFailed,
                .timedOut, .internationalRoamingOff, .dataNotAllowed, .secureConnectionFailed].contains(u.code)
    }

    public enum Fetch: Equatable {
        case ok
        case failed(String)
    }

    /// The two network steps. The real one lives with the engine bridge; checks pass fakes.
    public struct Backend {
        /// `POST /v1/retrieve`; the raw answer. Throws when the server is down or refuses.
        public var retrieve: ([String: Any]) async throws -> Data
        /// Downloads one object of the selection into the project's workspace folder (purpose `prep`). nil = not wired.
        public var fetch: ((Item, _ projectDir: String) async -> Fetch)?
        public init(retrieve: @escaping ([String: Any]) async throws -> Data,
                    fetch: ((Item, String) async -> Fetch)?) {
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
        catch is SignedOut { return .needsServer(.signedOut) }
        catch { return .needsServer(isOffline(error) ? .offline : .retrieve) }
        guard let sel = parse(answer) else { return .needsServer(.badAnswer) }
        if !sel.objects.isEmpty, backend.fetch == nil { return .needsServer(.noDownload) }
        let dir = WorkspaceService.projectDir(p, support: support)
        var rep = Report(truncated: sel.truncated, capApplied: sel.capApplied)
        for item in sel.objects {
            if cancelled() { return .needsServer(.stopped) }
            guard let fetch = backend.fetch, case .ok = await fetch(item, dir) else { return .needsServer(.download) }
            rep.downloaded += 1
        }
        return .ready(rep)
    }

    // MARK: the real retrieve

    /// No Pacenote access token (signed out): `run` answers `.needsServer(.signedOut)`.
    public struct SignedOut: Error { public init() {} }
    /// The server answered with a status other than 200 (the body is not kept, it may hold text of the call).
    public struct Refused: Error { public let status: Int }

    /// `POST <base>/v1/retrieve` with the body as JSON and the access token as Bearer. The token is never logged.
    public static func retrieveRequest(base: URL, token: String, body: [String: Any]) -> URLRequest? {
        guard let data = try? JSONSerialization.data(withJSONObject: body, options: [.sortedKeys]) else { return nil }
        var r = URLRequest(url: base.appendingPathComponent("v1").appendingPathComponent("retrieve"))
        r.httpMethod = "POST"
        r.timeoutInterval = 30
        r.setValue("application/json", forHTTPHeaderField: "Content-Type")
        r.setValue("application/json", forHTTPHeaderField: "Accept")
        r.setValue("Bearer " + token, forHTTPHeaderField: "Authorization")
        r.httpBody = data
        return r
    }

    /// The real `retrieve` step: a token (nil = signed out), the request, the transport (URLSession in the app, a fake in
    /// the checks). Anything but 200 throws, so the run is "needs the server".
    public static func liveRetrieve(base: URL, token: @escaping () async -> String?,
                                    transport: @escaping (URLRequest) async throws -> (Data, Int)) -> ([String: Any]) async throws -> Data {
        return { body in
            guard let t = await token() else { throw SignedOut() }
            guard let req = retrieveRequest(base: base, token: t, body: body) else { throw Refused(status: 0) }
            let (data, status) = try await transport(req)
            guard status == 200 else { throw Refused(status: status) }
            return data
        }
    }

    // MARK: the real download (PB-122-int-M, D8)

    /// A colleague's file lands under this folder of the workspace project, by owner, so it never takes the path of
    /// one of the person's own files (a colleague's `rel_path` is relative to their folder, not this one).
    public static let teamFolder = "from-team"
    /// The purpose word of the `fetch` op (and of the server's download).
    public static let fetchPurpose = "prep"

    /// The manifest call key of the material downloaded for one upcoming call (`neededCalls` keeps it for that call).
    /// The Up next id when there is one, else the call's title key and day.
    public static func prepCallKey(callID: String?, title: String, date: Date) -> String {
        if let c = callID, let u = UUID(uuidString: c) { return "prep/" + u.uuidString.lowercased() }
        let slug = title.lowercased().unicodeScalars.map { CharacterSet.alphanumerics.contains($0) ? String($0) : "-" }.joined()
            .split(separator: "-").joined(separator: "-")
        let day = String(iso(date).prefix(10))
        return "prep/" + day + "-" + String((slug.isEmpty ? "call" : slug).prefix(60))
    }

    /// Where one selected object lands inside the workspace project folder. Own material goes back to its own path;
    /// a colleague's (or an unknown owner's) under `teamFolder/<owner>/`; no safe path = `<kind>-<id>` there or in
    /// `from-server/`. Always one safe relative path.
    public static func landing(_ item: Item, rel: String?, me: String) -> String {
        let own = !me.isEmpty && item.ownerID == me.lowercased()
        let safe = RemoteOpen.safeRel(rel)
        let kind = item.kind.unicodeScalars.allSatisfy({ CharacterSet.alphanumerics.contains($0) || $0 == "_" }) && !item.kind.isEmpty ? item.kind : "file"
        let fallback = kind + "-" + String(item.objectID.prefix(8))
        if own { return safe ?? ("from-server/" + fallback) }
        let owner = RemoteOpen.safeID(item.ownerID) ? String(item.ownerID.prefix(8)) : "unknown"
        return teamFolder + "/" + owner + "/" + (safe ?? fallback)
    }

    /// What the download step needs from the app: the objects' server project id (D5), the call key, the person's user
    /// id, `GET /v1/objects/{id}` (raw body; throws when it fails) and the worker (`SX3Service.request`, `newID`).
    public struct WorkerFetch {
        public var projectID: String
        public var call: String
        public var me: String
        public var meta: (String) async throws -> Data
        public var request: (SX3Engine.Command) async throws -> SX3Engine.Event
        public var newID: () -> String
        public init(projectID: String, call: String, me: String, meta: @escaping (String) async throws -> Data,
                    request: @escaping (SX3Engine.Command) async throws -> SX3Engine.Event, newID: @escaping () -> String) {
            self.projectID = projectID; self.call = call; self.me = me; self.meta = meta; self.request = request; self.newID = newID
        }
    }

    /// The `fetch` step of `Backend` over the worker: the object's path from its metadata, one `fetch` op per object
    /// into the workspace project folder (purpose `prep`, the upcoming call's key), `.ok` only when the worker lists the
    /// file as done. Any failure (metadata, the worker, a failed item) is `.failed`, so the run is "needs the server".
    public static func workerFetch(_ w: WorkerFetch) -> (Item, String) async -> Fetch {
        return { item, dir in
            guard !w.projectID.isEmpty else { return .failed("no_project_id") }
            let rel: String?
            do { rel = RemoteOpen.meta(try await w.meta(item.objectID))?.relPath }
            catch { return .failed(isOffline(error) ? "offline" : "meta") }
            let land = landing(item, rel: rel, me: w.me)
            let op = SX3Engine.Command.fetch(id: w.newID(), project: w.projectID,
                                             items: [SX3Engine.FetchItem(objectID: item.objectID, rel: land)],
                                             dest: dir, purpose: fetchPurpose, call: w.call)
            guard let answer = try? await w.request(op) else { return .failed("worker") }
            guard case .fetchedItems(let f) = answer else { return .failed("bad_answer") }
            if let bad = f.failed.first { return .failed(bad.code.isEmpty ? "download" : bad.code) }
            return f.done.contains(land) ? .ok : .failed("download")
        }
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
