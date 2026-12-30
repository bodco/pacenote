import Foundation
import Security

// PB-122 (SX3) app-T2, spec 8.2 and 3.1: the bridge between the app and the SX3 engine worker (the Python core,
// breakdown decision 1). Swift keeps what only the Mac has (the Keychain, the call state, the battery and the network)
// and drives the worker over JSON lines, the way it drives the evidence worker.
//
// Secrets: the session token and the dedup key reach the worker ONLY over its stdin. They are never in the process
// arguments, never in its environment, never in a log line (the worker's stderr and its log events are redacted before
// the log sink sees them). The token is short-lived (15 minutes), so it is sent again whenever the worker asks.
//
// The protocol (version 1). The Python worker `livetips_m0.sx3.worker` exists and follows these shapes; the module and its arguments are parameters here, so it can change without touching the bridge.
//   app -> worker (stdin), one JSON object per line:
//     {"op":"hello","v":1,"api":"<server base>","token":"<access token>","dedup_key":"<base64, 32 bytes>"}  first line
//     {"op":"token","token":"<access token>"}                         a fresh token (after need_token, or pushed)
//     {"op":"start","project":"<uid>","dry_run":true|false}            inventory (dry run) or upload of one project
//     {"op":"pause","reason":"call"|"battery"|"metered"}  {"op":"resume"}  {"op":"stop"}
//   worker -> app (stdout), one JSON object per line; an unknown event or field is ignored:
//     {"event":"ready","v":1}
//     {"event":"progress","files_done":n,"files_total":n,"bytes_done":n,"bytes_total":n}
//     {"event":"state","state":"running"|"paused"|"done"|"failed","reason":"..."}
//     {"event":"need_token"}
//     {"event":"needs_fetch","ref":"<file ref>"}       a file listed with a Drive id but gone locally (engine-T8)
//     {"event":"error","code":"...","message":"..."}   {"event":"log","message":"..."}
// PB-122-int adds ops and events without changing v (docs/specs/PB-122-int-integration.md section 3): every new op
// carries an `id` and its answering event carries the same `id`; a `state` or an `error` line with that `id` ends or
// refuses the op. `mode{project,mode}` is answered with `mode_ack{project,mode,ok}`. Modes on the wire are m1, m2, m3.

public enum SX3Engine {
    public static let protocolVersion = 1
    /// The worker module of the Python core (`python -u -m <module>`).
    public static let workerModule = "livetips_m0.sx3.worker"

    // MARK: spawn

    /// What a worker process is started with. Built before the process, so a check can read it; `configure` copies it
    /// onto the Process unchanged.
    public struct Spawn: Equatable {
        public var executable: String
        public var arguments: [String]
        public var environment: [String: String]
        public var directory: String?
        public init(executable: String, arguments: [String], environment: [String: String], directory: String? = nil) {
            self.executable = executable; self.arguments = arguments; self.environment = environment; self.directory = directory
        }

        /// True when no secret is in the arguments, the executable path or the environment (names and values).
        public func clean(of secrets: [String]) -> Bool {
            let s = secrets.filter { !$0.isEmpty }
            let parts = [executable] + arguments + (directory.map { [$0] } ?? []) + environment.keys + environment.values
            return !parts.contains { p in s.contains { p.contains($0) } }
        }

        public func configure(_ p: Process) {
            p.executableURL = URL(fileURLWithPath: executable)
            p.arguments = arguments
            p.environment = environment
            if let directory { p.currentDirectoryURL = URL(fileURLWithPath: directory) }
        }
    }

    /// The environment of a worker: the base without any entry that carries a secret (by value), plus the support folder.
    public static func environment(base: [String: String], support: String, secrets: [String]) -> [String: String] {
        let s = secrets.filter { !$0.isEmpty }
        var env = base.filter { kv in !s.contains { kv.value.contains($0) || kv.key.contains($0) } }
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONUNBUFFERED"] = "1"
        env["LT_SUPPORT_DIR"] = support
        return env
    }

    /// The worker of the Python core: `python -u -m livetips_m0.sx3.worker`, in the core's folder. No secret goes here.
    public static func spawn(python: String, coreDir: String, support: String, base: [String: String],
                             secrets: [String], module: String = workerModule) -> Spawn {
        Spawn(executable: python, arguments: ["-u", "-m", module],
              environment: environment(base: base, support: support, secrets: secrets), directory: coreDir)
    }

    // MARK: app -> worker

    public enum Command: Equatable {
        case token(String)
        case start(project: String, dryRun: Bool)
        case pause(PauseReason)
        case resume
        case stop
        // PB-122-int (docs/specs/PB-122-int-integration.md section 3): additive ops; `project` is the server project id
        /// The extended `start`: a dry run answers `dry_run`, a real move ends with `state done|failed`. `target` is M2 or M3.
        case migrate(id: String, project: String, root: String, slug: String, target: StorageMode, dryRun: Bool, exclusions: SyncExclusions?)
        /// The answer to `needs_fetch` (no answering event).
        case fetched(id: String, ref: String, path: String)
        case deletePlan(id: String, project: String, root: String)
        case deleteApply(id: String, project: String, root: String, planID: String)
        case switchPlan(id: String, project: String, root: String, from: StorageMode, to: StorageMode)
        case switchMode(id: String, project: String, root: String, from: StorageMode, to: StorageMode, planID: String)
        case uploadPending(id: String, project: String, workspace: String)
        /// PB-285: the project's graph. `org` (the server organization) and `uid` (the project's evidence store) switch the graph
        /// on for the project (the worker keeps them); `configOnly` sends nothing now, otherwise the graph of the calls goes up.
        case graphUpload(id: String, project: String, org: String, uid: String, configOnly: Bool)
        /// PB-285: the 90-day backfill (the person's own calls read under the daily allowance, then uploaded).
        case graphBackfill(id: String, project: String, org: String, uid: String)
        case fetch(id: String, project: String, items: [FetchItem], dest: String, purpose: String, call: String)
        case mirrorCheck(id: String, project: String, root: String)
        case mirrorSweep(id: String, project: String, root: String)
        /// D4: the app's answer to a `mode` event; `mode` is the wire word read back from projects.json.
        case modeAck(project: String, mode: String, ok: Bool)

        /// The id an answering event carries; nil for the ops of protocol v1 and for `mode_ack`.
        public var id: String? {
            switch self {
            case .migrate(let i, _, _, _, _, _, _), .fetched(let i, _, _), .deletePlan(let i, _, _), .deleteApply(let i, _, _, _),
                 .switchPlan(let i, _, _, _, _), .switchMode(let i, _, _, _, _, _), .uploadPending(let i, _, _),
                 .fetch(let i, _, _, _, _, _), .mirrorCheck(let i, _, _), .mirrorSweep(let i, _, _),
                 .graphUpload(let i, _, _, _, _), .graphBackfill(let i, _, _, _):
                return i
            case .token, .start, .pause, .resume, .stop, .modeAck: return nil
            }
        }

        /// A real move or a switch: it runs until `state done|failed` (hours, paused during a call), so no default timeout.
        public var longRunning: Bool {
            switch self {
            case .migrate(_, _, _, _, _, let dry, _): return !dry
            case .switchMode: return true
            default: return false
            }
        }

        /// True when an event with the same id answers this op (`fetched` and `mode_ack` are one way).
        public var answered: Bool {
            guard id != nil else { return false }
            if case .fetched = self { return false }
            return true
        }
    }

    /// One file of a `fetch` op.
    public struct FetchItem: Equatable {
        public var objectID: String
        public var rel: String
        public init(objectID: String, rel: String) { self.objectID = objectID; self.rel = rel }
    }

    /// The mode names on the wire (lowercase `m1|m2|m3`, section 1); `StorageMode` keeps the server names on disk.
    public static func wire(_ m: StorageMode) -> String {
        switch m {
        case .local: return "m1"
        case .server: return "m2"
        case .serverCopy: return "m3"
        }
    }

    /// nil for a word that is not `m1`, `m2` or `m3`.
    public static func mode(wire s: String) -> StorageMode? {
        switch s {
        case "m1": return .local
        case "m2": return .server
        case "m3": return .serverCopy
        default: return nil
        }
    }

    /// The exclusions as `Exclusions.from_dict` reads them: an explicit null switches a size limit off.
    static func exclusionsObject(_ e: SyncExclusions) -> [String: Any] {
        ["patterns": e.patterns, "archive_exts": e.archiveExts,
         "exclude_archive_mb": e.excludeArchiveMB.map { $0 as Any } ?? NSNull(),
         "exclude_file_mb": e.excludeFileMB.map { $0 as Any } ?? NSNull()]
    }

    static func line(_ o: [String: Any]) -> Data {
        // no escaped slashes: a base64 key keeps its exact text, so redaction by value finds it if a worker echoes it
        var d = (try? JSONSerialization.data(withJSONObject: o, options: [.sortedKeys, .withoutEscapingSlashes])) ?? Data("{}".utf8)
        d.append(10)
        return d
    }

    /// The first line on stdin: who the worker talks to and with which secrets.
    public static func hello(api: String, token: String, dedupKey: String) -> Data {
        line(["op": "hello", "v": protocolVersion, "api": api, "token": token, "dedup_key": dedupKey])
    }

    public static func encode(_ c: Command) -> Data {
        switch c {
        case .token(let t): return line(["op": "token", "token": t])
        case .start(let p, let dry): return line(["op": "start", "project": p, "dry_run": dry])
        case .pause(let r): return line(["op": "pause", "reason": r.rawValue])
        case .resume: return line(["op": "resume"])
        case .stop: return line(["op": "stop"])
        case let .migrate(id, p, root, slug, target, dry, excl):
            var o: [String: Any] = ["op": "start", "id": id, "project": p, "root": root, "slug": slug, "target": wire(target), "dry_run": dry]
            if let excl { o["exclusions"] = exclusionsObject(excl) }
            return line(o)
        case let .fetched(id, ref, path): return line(["op": "fetched", "id": id, "ref": ref, "path": path])
        case let .deletePlan(id, p, root): return line(["op": "delete_plan", "id": id, "project": p, "root": root])
        case let .deleteApply(id, p, root, plan): return line(["op": "delete_apply", "id": id, "project": p, "root": root, "plan_id": plan])
        case let .switchPlan(id, p, root, from, to):
            return line(["op": "switch_plan", "id": id, "project": p, "root": root, "from": wire(from), "to": wire(to)])
        case let .switchMode(id, p, root, from, to, plan):
            return line(["op": "switch", "id": id, "project": p, "root": root, "from": wire(from), "to": wire(to), "plan_id": plan])
        case let .uploadPending(id, p, ws): return line(["op": "upload_pending", "id": id, "project": p, "workspace": ws])
        case let .graphUpload(id, p, org, uid, only):
            return line(["op": "graph_upload", "id": id, "project": p, "org_id": org, "uid": uid, "config_only": only])
        case let .graphBackfill(id, p, org, uid): return line(["op": "graph_backfill", "id": id, "project": p, "org_id": org, "uid": uid])
        case let .fetch(id, p, items, dest, purpose, call):
            return line(["op": "fetch", "id": id, "project": p, "items": items.map { ["object_id": $0.objectID, "rel": $0.rel] },
                         "dest": dest, "purpose": purpose, "call": call])
        case let .mirrorCheck(id, p, root): return line(["op": "mirror_check", "id": id, "project": p, "root": root])
        case let .mirrorSweep(id, p, root): return line(["op": "mirror_sweep", "id": id, "project": p, "root": root])
        case let .modeAck(p, m, ok): return line(["op": "mode_ack", "project": p, "mode": m, "ok": ok])
        }
    }

    // MARK: worker -> app

    public struct Progress: Equatable {
        public var filesDone = 0, filesTotal = 0
        public var bytesDone: Int64 = 0, bytesTotal: Int64 = 0
        public init(filesDone: Int = 0, filesTotal: Int = 0, bytesDone: Int64 = 0, bytesTotal: Int64 = 0) {
            self.filesDone = filesDone; self.filesTotal = filesTotal; self.bytesDone = bytesDone; self.bytesTotal = bytesTotal
        }
        /// 0...1 by bytes (recordings dominate the time), else by files; 0 when nothing is known yet.
        public var fraction: Double {
            if bytesTotal > 0 { return min(1, max(0, Double(bytesDone) / Double(bytesTotal))) }
            if filesTotal > 0 { return min(1, max(0, Double(filesDone) / Double(filesTotal))) }
            return 0
        }
    }

    // PB-122-int section 3: what the new events carry. Every count reads 0 when missing or not a number.
    public struct Excluded: Equatable {
        public var rule: String, files: Int, bytes: Int64
        public init(rule: String, files: Int, bytes: Int64) { self.rule = rule; self.files = files; self.bytes = bytes }
    }
    public struct DryRun: Equatable {
        public var id = "", files = 0, bytes: Int64 = 0, recordingBytes: Int64 = 0
        public var excluded: [Excluded] = []
        public var removeFiles = 0, removeBytes: Int64 = 0
        public var syncedFolders: [String] = []
        public init() {}
    }
    public struct DeletePlan: Equatable {
        public var id = "", planID = "", files = 0, bytes: Int64 = 0, blockers: [String] = []
        public init() {}
    }
    public struct Deleted: Equatable {
        public var id = "", files = 0, bytes: Int64 = 0
        public init() {}
    }
    public struct SwitchPlan: Equatable {
        public var id = "", planID = "", files = 0, bytes: Int64 = 0
        /// Counts; a worker that sends lists is read by their length.
        public var expired = 0, changed = 0
        public var blockers: [String] = []
        public init() {}
    }
    public struct Pending: Equatable {
        public var id = "", project = "", files = 0, calls = 0, confirmed = 0
        /// ISO 8601 time of the oldest waiting file; nil when nothing waits.
        public var oldest: String?
        /// PB-279: why the pass started nothing (a `PauseReason` raw value: call, battery, metered); nil when it ran.
        public var paused: String?
        public init() {}
    }
    public struct FailedItem: Equatable {
        public var rel: String, code: String
        public init(rel: String, code: String) { self.rel = rel; self.code = code }
    }
    public struct FetchedItems: Equatable {
        public var id = "", done: [String] = [], failed: [FailedItem] = []
        public init() {}
    }
    public struct Overwritten: Equatable {
        public var rel: String, aside: String
        public init(rel: String, aside: String) { self.rel = rel; self.aside = aside }
    }
    public struct MirrorReport: Equatable {
        public var id = "", restored: [String] = [], overwritten: [Overwritten] = [], ownNew: [String] = [], ownRemoved: [String] = []
        public init() {}
    }

    /// PB-438: the counts of a move's final `state` (`migrate.report`): why it stopped and what stays here.
    /// `calls` are call names, shown to the person in the window and in Settings > Storage; never written to a log.
    public struct StopReport: Equatable, Codable {
        public var calls: [String] = []
        public var callCount = 0, callFiles = 0, upload = 0, fetch = 0, keptHere = 0
        /// PB-438 (part 2): the calls the person keeps off the server (Don't sync); optional so a stored failure decodes.
        public var keptCalls: [String]?
        public init(calls: [String] = [], callCount: Int? = nil, callFiles: Int = 0, upload: Int = 0, fetch: Int = 0, keptHere: Int = 0,
                    keptCalls: [String]? = nil) {
            self.calls = calls; self.callCount = callCount ?? calls.count; self.callFiles = callFiles
            self.upload = upload; self.fetch = fetch; self.keptHere = keptHere; self.keptCalls = keptCalls
        }
        /// The calls not on the server yet: the named calls, else the count of their files.
        public var callsWaiting: Int { max(callCount, calls.count) > 0 ? max(callCount, calls.count) : callFiles }
    }

    /// PB-285: one graph pass (`graph`): counts and codes only, never a text of a call.
    public struct GraphReport: Equatable {
        public var id = "", project = "", phase = "", status = "", why: String?
        public var verified = false, again = false
        public var pending = 0, rejected = 0, mismatched = 0, overridesPending = 0, callsDone = 0, callsTotal = 0
        public init() {}
    }
    /// PB-285: the backfill's progress (`graph_progress`), for the migration screen.
    public struct GraphProgress: Equatable {
        public var id = "", project = "", phase = "", callsDone = 0, callsTotal = 0
        public init() {}
        public init(project: String, callsDone: Int, callsTotal: Int) {
            self.project = project; phase = "backfill"; self.callsDone = callsDone; self.callsTotal = callsTotal
        }
    }

    public enum Event: Equatable {
        case ready(version: Int)
        case progress(Progress)
        /// PB-438: `report` holds the counts of a move's end (empty for every other state line).
        case state(String, reason: String?, report: StopReport = StopReport())
        case needToken
        case needsFetch(ref: String)
        case error(code: String, message: String)
        case log(String)
        // PB-122-int section 3
        case dryRun(DryRun)
        case deletePlan(DeletePlan)
        case deleted(Deleted)
        case switchPlan(SwitchPlan)
        /// D4: the worker set the mode on the server and waits for `mode_ack`. `mode` is the wire word as sent (an
        /// unknown word is kept so the app can still answer `ok: false`).
        case mode(project: String, mode: String)
        case pending(Pending)
        case fetchedItems(FetchedItems)
        case mirror(MirrorReport)
        case graph(GraphReport)
        case graphProgress(GraphProgress)
    }

    /// One stdout line with the id of the op it answers (nil when the line has none).
    public struct Message: Equatable {
        public var id: String?
        public var event: Event
        public init(id: String?, event: Event) { self.id = id; self.event = event }
    }

    static func int64(_ v: Any?) -> Int64 {
        if let n = v as? NSNumber, CFGetTypeID(n) != CFBooleanGetTypeID() { return max(0, n.int64Value) }
        return 0
    }

    /// A count, or the length of a list.
    static func count(_ v: Any?) -> Int { (v as? [Any]).map(\.count) ?? Int(int64(v)) }

    static func strings(_ v: Any?) -> [String] { ((v as? [Any]) ?? []).compactMap { $0 as? String } }

    static func objects(_ v: Any?) -> [[String: Any]] { ((v as? [Any]) ?? []).compactMap { $0 as? [String: Any] } }

    /// One stdout line; nil for an empty, broken or unknown line (ignored, so a newer worker does not stop an older app).
    public static func event(_ data: Data) -> Event? { message(data)?.event }

    /// One stdout line with its `id`; nil as `event(_:)`.
    public static func message(_ data: Data) -> Message? {
        guard let o = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any], let e = o["event"] as? String,
              let ev = event(e, o) else { return nil }
        let id = (o["id"] as? String).flatMap { $0.isEmpty ? nil : $0 }
        return Message(id: id, event: ev)
    }

    static func event(_ e: String, _ o: [String: Any]) -> Event? {
        let id = (o["id"] as? String) ?? ""
        switch e {
        case "dry_run":
            var d = DryRun(); d.id = id
            d.files = count(o["files"]); d.bytes = int64(o["bytes"]); d.recordingBytes = int64(o["recording_bytes"])
            d.excluded = objects(o["excluded"]).map { Excluded(rule: ($0["rule"] as? String) ?? "", files: count($0["files"]), bytes: int64($0["bytes"])) }
            d.removeFiles = count(o["remove_files"]); d.removeBytes = int64(o["remove_bytes"]); d.syncedFolders = strings(o["synced_folders"])
            return .dryRun(d)
        case "delete_plan":
            var d = DeletePlan(); d.id = id; d.planID = (o["plan_id"] as? String) ?? ""
            d.files = count(o["files"]); d.bytes = int64(o["bytes"]); d.blockers = strings(o["blockers"])
            return .deletePlan(d)
        case "deleted":
            var d = Deleted(); d.id = id; d.files = count(o["files"]); d.bytes = int64(o["bytes"])
            return .deleted(d)
        case "switch_plan":
            var s = SwitchPlan(); s.id = id; s.planID = (o["plan_id"] as? String) ?? ""
            s.files = count(o["files"]); s.bytes = int64(o["bytes"]); s.expired = count(o["expired"]); s.changed = count(o["changed"])
            s.blockers = strings(o["blockers"])
            return .switchPlan(s)
        case "mode":
            guard let p = o["project"] as? String, !p.isEmpty, let m = o["mode"] as? String else { return nil }
            return .mode(project: p, mode: m)
        case "pending":
            var p = Pending(); p.id = id; p.project = (o["project"] as? String) ?? ""
            p.files = count(o["files"]); p.calls = count(o["calls"]); p.confirmed = count(o["confirmed"])
            p.oldest = (o["oldest"] as? String).flatMap { $0.isEmpty ? nil : $0 }
            p.paused = (o["paused"] as? String).flatMap { $0.isEmpty ? nil : $0 }
            return .pending(p)
        case "fetched_items":
            var f = FetchedItems(); f.id = id; f.done = strings(o["done"])
            f.failed = objects(o["failed"]).map { FailedItem(rel: ($0["rel"] as? String) ?? "", code: ($0["code"] as? String) ?? "") }
            return .fetchedItems(f)
        case "mirror":
            var m = MirrorReport(); m.id = id; m.restored = strings(o["restored"]); m.ownNew = strings(o["own_new"])
            m.ownRemoved = strings(o["own_removed"])
            m.overwritten = objects(o["overwritten"]).map { Overwritten(rel: ($0["rel"] as? String) ?? "", aside: ($0["aside"] as? String) ?? "") }
            return .mirror(m)
        case "graph":
            var g = GraphReport(); g.id = id; g.project = (o["project"] as? String) ?? ""; g.phase = (o["phase"] as? String) ?? ""
            g.status = (o["status"] as? String) ?? ""; g.why = o["why"] as? String
            g.verified = (o["verified"] as? Bool) ?? false; g.again = (o["again"] as? Bool) ?? false
            g.pending = count(o["pending"]); g.rejected = count(o["rejected"]); g.mismatched = count(o["mismatched"])
            g.overridesPending = count(o["overrides_pending"]); g.callsDone = count(o["calls_done"]); g.callsTotal = count(o["calls_total"])
            return .graph(g)
        case "graph_progress":
            var g = GraphProgress(); g.id = id; g.project = (o["project"] as? String) ?? ""; g.phase = (o["phase"] as? String) ?? ""
            g.callsDone = count(o["calls_done"]); g.callsTotal = count(o["calls_total"])
            return .graphProgress(g)
        default: return v1Event(e, o)
        }
    }

    static func v1Event(_ e: String, _ o: [String: Any]) -> Event? {
        switch e {
        case "ready": return .ready(version: Int(int64(o["v"])))
        case "progress":
            return .progress(Progress(filesDone: Int(int64(o["files_done"])), filesTotal: Int(int64(o["files_total"])),
                                      bytesDone: int64(o["bytes_done"]), bytesTotal: int64(o["bytes_total"])))
        case "state":
            guard let s = o["state"] as? String, !s.isEmpty else { return nil }
            let names = strings(o["calls"])
            let rep = StopReport(calls: names, callCount: names.count, callFiles: count(o["call_files"]), upload: count(o["upload"]),
                                 fetch: count(o["fetch"]), keptHere: count(o["kept_here"]),
                                 keptCalls: o["kept_calls"] == nil ? nil : strings(o["kept_calls"]))
            return .state(s, reason: o["reason"] as? String, report: rep)
        case "need_token": return .needToken
        case "needs_fetch":
            guard let r = o["ref"] as? String, !r.isEmpty else { return nil }
            return .needsFetch(ref: r)
        case "error": return .error(code: (o["code"] as? String) ?? "", message: (o["message"] as? String) ?? "")
        case "log": return .log((o["message"] as? String) ?? "")
        default: return nil
        }
    }

    // MARK: state for the UI

    /// Spec 8.2 step 2: why an upload waits. The raw value is the protocol word and the end of the L10n key
    /// `storage.migrate.paused.<reason>`.
    public enum PauseReason: String, CaseIterable {
        case call, battery, metered
        public var textKey: String { "storage.migrate.paused." + rawValue }
    }

    public enum Phase: Equatable {
        case idle, starting, running
        case paused(PauseReason)
        case done
        case failed(String)
    }

    /// What the migration screen shows (app-T7 reads it).
    public struct Status: Equatable {
        public var phase: Phase = .idle
        public var progress = Progress()
        public var lastError: String?
        public var needsFetch: [String] = []
        public init() {}

        public mutating func apply(_ e: Event) {
            switch e {
            case .ready: if phase == .idle || phase == .starting { phase = .running }
            case .progress(let p): progress = p
            case .state(let s, let reason, _):
                switch s {
                case "running": phase = .running
                case "paused": phase = .paused(reason.flatMap(PauseReason.init(rawValue:)) ?? .call)
                case "done": phase = .done
                case "failed": phase = .failed(reason ?? "failed")
                default: break
                }
            case .error(let code, _): lastError = code.isEmpty ? "error" : code
            case .needsFetch(let ref): if !needsFetch.contains(ref) { needsFetch.append(ref) }
            case .needToken, .log: break
            case .dryRun, .deletePlan, .deleted, .switchPlan, .mode, .pending, .fetchedItems, .mirror, .graph, .graphProgress: break
            }
        }

        /// The worker ended without saying done or failed: the run stopped (a restart resumes from the manifest).
        public mutating func exited(status: Int32) {
            switch phase {
            case .done, .failed: break
            default: phase = .failed("exited \(status)")
            }
        }
    }

    // MARK: pause rules (spec 8.2 step 2)

    public struct Conditions: Equatable {
        public var inCall = false
        public var onBattery = false
        /// 0...100, nil when not known (a Mac without a battery).
        public var batteryPercent: Int?
        public var metered = false
        public init(inCall: Bool = false, onBattery: Bool = false, batteryPercent: Int? = nil, metered: Bool = false) {
            self.inCall = inCall; self.onBattery = onBattery; self.batteryPercent = batteryPercent; self.metered = metered
        }
    }

    public static let batteryFloor = 20

    /// PB-279: the battery level in whole percent from the power source's current and maximum capacity; nil when either
    /// is not known (a Mac without a battery), so an unknown level never pauses.
    public static func batteryPercent(current: Int?, max: Int?) -> Int? {
        guard let current, let max, max > 0, current >= 0 else { return nil }
        return Swift.min(100, current * 100 / max)
    }

    /// Paused during a call, on battery under 20% and on a metered network; nil = may run. A call wins (it is the
    /// product), then the battery, then the network.
    public static func pauseReason(_ c: Conditions) -> PauseReason? {
        if c.inCall { return .call }
        if c.onBattery, let p = c.batteryPercent, p < batteryFloor { return .battery }
        if c.metered { return .metered }
        return nil
    }

    // MARK: redaction

    /// A log line without the secrets: each given value, any `pna_` token and any `Bearer` value is replaced.
    public static func redact(_ s: String, secrets: [String]) -> String {
        var out = s
        for v in secrets where !v.isEmpty { out = out.replacingOccurrences(of: v, with: "[redacted]") }
        for pattern in [#"pna_[A-Za-z0-9._\-]+"#, #"(?i)bearer\s+[A-Za-z0-9._\-~+/=]+"#] {
            if let re = try? NSRegularExpression(pattern: pattern) {
                out = re.stringByReplacingMatches(in: out, range: NSRange(out.startIndex..., in: out), withTemplate: "[redacted]")
            }
        }
        return out
    }

    // MARK: the dedup key (spec 3.1, contract 2.5)

    public enum DedupKey: Equatable {
        case key(String)
        /// In the Keychain but not readable (the prompt was denied) or not a valid key: never replaced by a new one,
        /// since a new key would make every uploaded file look changed.
        case unreadable
        case saveFailed
    }

    public static let dedupKeyBytes = 32

    public static func validDedupKey(_ s: String?) -> Bool {
        guard let s, let d = Data(base64Encoded: s) else { return false }
        return d.count == dedupKeyBytes
    }

    public static func randomDedupKey() -> String? {
        var b = [UInt8](repeating: 0, count: dedupKeyBytes)
        guard SecRandomCopyBytes(kSecRandomDefault, b.count, &b) == errSecSuccess else { return nil }
        return Data(b).base64EncodedString()
    }

    /// The person's dedup key: the stored one, or a new one when none is stored. Pure over the store (CoreChecks).
    public static func dedupKey(has: () -> Bool, get: () -> String?, set: (String) -> Bool,
                                random: () -> String? = randomDedupKey) -> DedupKey {
        if has() {
            let v = get()
            return validDedupKey(v) ? .key(v!) : .unreadable
        }
        guard let k = random(), validDedupKey(k), set(k) else { return .saveFailed }
        return .key(k)
    }

    public static func dedupKey(store: SecretStore) -> DedupKey {
        dedupKey(has: { store.has(.sx3DedupKey) }, get: { store.get(.sx3DedupKey) }, set: { store.set(.sx3DedupKey, $0) })
    }
}

/// One running SX3 worker. Starts the process from a `Spawn`, writes the hello (token, dedup key) to its stdin, reads
/// its events into a `Status`, answers `need_token` with a fresh token, and pauses or resumes it from the conditions.
/// Callbacks come on `queue`. The log sink gets only redacted text.
public final class SX3Worker {
    public enum StartError: Error, Equatable { case flagOff, noToken, noDedupKey(SX3Engine.DedupKey), launch(String), alreadyRunning }

    private let spawn: SX3Engine.Spawn
    private let api: String
    private let token: () async -> String?
    private let dedupKey: String
    private let log: (String) -> Void
    private let onStatus: (SX3Engine.Status) -> Void
    /// PB-122-int: every event with the id of the op it answers, in the order read, on `queue` (after its status).
    private let onEvent: ((String?, SX3Engine.Event) -> Void)?
    /// PB-122-int: the process ended (the code), on `queue` after the last event and status.
    private let onExit: ((Int32) -> Void)?
    private let queue: DispatchQueue
    private let lock = NSLock()
    private var process: Process?
    private var stdin: FileHandle?
    private var secrets: [String]
    private var status = SX3Engine.Status()
    private var pausedFor: SX3Engine.PauseReason?

    public init(spawn: SX3Engine.Spawn, api: String, dedupKey: String, token: @escaping () async -> String?,
                queue: DispatchQueue = .main, log: @escaping (String) -> Void, onStatus: @escaping (SX3Engine.Status) -> Void,
                onEvent: ((String?, SX3Engine.Event) -> Void)? = nil, onExit: ((Int32) -> Void)? = nil) {
        self.spawn = spawn; self.api = api; self.dedupKey = dedupKey; self.token = token
        self.queue = queue; self.log = log; self.onStatus = onStatus; self.onEvent = onEvent; self.onExit = onExit
        self.secrets = [dedupKey]
    }

    public var current: SX3Engine.Status { lock.lock(); defer { lock.unlock() }; return status }
    public var running: Bool { lock.lock(); defer { lock.unlock() }; return process?.isRunning == true }

    private func redacted(_ s: String) -> String {
        lock.lock(); let sec = secrets; lock.unlock()
        return SX3Engine.redact(s, secrets: sec)
    }

    private func remember(_ t: String) { lock.lock(); if !secrets.contains(t) { secrets.append(t) }; lock.unlock() }

    /// Applies an event and queues the new status while the lock is held, so the statuses arrive in the order applied.
    private func emit(_ e: SX3Engine.Event, id: String? = nil) {
        lock.lock(); defer { lock.unlock() }
        status.apply(e)
        let s = status
        let each = onEvent
        queue.async { self.onStatus(s); each?(id, e) }
    }

    /// The worker's own words (a failure reason, an error code) go to the UI redacted too.
    private func cleaned(_ e: SX3Engine.Event) -> SX3Engine.Event {
        switch e {
        case .state(let s, let r, var rep): rep.calls = rep.calls.map(redacted); return .state(s, reason: r.map(redacted), report: rep)
        case .error(let c, let m): return .error(code: redacted(c), message: redacted(m))
        default: return e
        }
    }

    private func say(_ s: String) { let r = redacted(s); queue.async { self.log(r) } }

    /// Starts the worker. Refuses while the flag `sx3` is off, without a token, or when the spawn would carry a secret.
    public func start(flagOn: Bool) async throws {
        guard flagOn else { throw StartError.flagOff }
        guard SX3Engine.validDedupKey(dedupKey) else { throw StartError.noDedupKey(.unreadable) }
        guard let t = await token(), !t.isEmpty else { throw StartError.noToken }
        remember(t)
        lock.lock(); let sec = secrets; let already = process != nil; lock.unlock()
        guard !already else { throw StartError.alreadyRunning }
        guard spawn.clean(of: sec) else { throw StartError.launch("a secret in the spawn") }
        let p = Process()
        spawn.configure(p)
        let inp = Pipe(), out = Pipe(), err = Pipe()
        // a worker that dies must not take the app down with SIGPIPE on the next write
        _ = fcntl(inp.fileHandleForWriting.fileDescriptor, F_SETNOSIGPIPE, 1)
        p.standardInput = inp; p.standardOutput = out; p.standardError = err
        do { try p.run() } catch { throw StartError.launch(redacted(error.localizedDescription)) }
        lock.lock(); process = p; stdin = inp.fileHandleForWriting; status.phase = .starting; let paused = pausedFor; lock.unlock()
        say("sx3 worker: started")
        // the exit is applied after the last stdout line (as the evidence worker does), so a "done" is never followed
        // by a stale "failed"
        readLines(out.fileHandleForReading, each: { [weak self] l in self?.handle(l) }, end: { [weak self] in
            p.waitUntilExit()
            self?.exited(p.terminationStatus)
        })
        readLines(err.fileHandleForReading, each: { [weak self] l in self?.say("sx3 worker: " + (String(data: l, encoding: .utf8) ?? "")) })
        write(SX3Engine.hello(api: api, token: t, dedupKey: dedupKey))
        // a call (or a low battery, a metered network) that began before the start pauses the worker at once
        if let paused { write(SX3Engine.encode(.pause(paused))) }
    }

    private func exited(_ code: Int32) {
        lock.lock()
        status.exited(status: code)
        process = nil; stdin = nil       // pausedFor stays: a restart sends the pause again (start)
        let s = status
        let end = onExit
        queue.async { self.onStatus(s); end?(code) }
        lock.unlock()
        say("sx3 worker: exited \(code)")
    }

    public func send(_ c: SX3Engine.Command) {
        if case .token(let t) = c { remember(t) }
        write(SX3Engine.encode(c))
    }

    /// Pause or resume from the Mac's state (spec 8.2): sends only on a change.
    public func update(_ c: SX3Engine.Conditions) {
        let r = SX3Engine.pauseReason(c)
        lock.lock(); let was = pausedFor; pausedFor = r; lock.unlock()
        guard r != was else { return }
        send(r.map { .pause($0) } ?? .resume)
    }

    /// Asks the worker to stop, then ends it if it is still there after `grace` seconds.
    public func stop(grace: Double = 5) {
        send(.stop)
        lock.lock(); let p = process; lock.unlock()
        guard let p else { return }
        DispatchQueue.global().asyncAfter(deadline: .now() + grace) { if p.isRunning { p.terminate() } }
    }

    /// Ends the worker at once (the app quits, a check cleans up).
    public func terminate() { lock.lock(); let p = process; lock.unlock(); if p?.isRunning == true { p?.terminate() } }

    private func write(_ d: Data) {
        lock.lock(); let h = stdin; lock.unlock()
        guard let h else { return }
        do { try h.write(contentsOf: d) } catch { say("sx3 worker: stdin closed") }     // never the line itself
    }

    private func handle(_ l: Data) {
        guard let msg = SX3Engine.message(l) else { return }
        let e = cleaned(msg.event)
        switch e {
        case .needToken:
            Task {
                if let t = await self.token(), !t.isEmpty { self.send(.token(t)) } else { self.say("sx3 worker: no token") }
            }
        case .log(let m): say("sx3 worker: " + m)
        case .error(let code, let m): say("sx3 worker: error \(code) " + m)
        default: break
        }
        emit(e, id: msg.id)
    }

    private func readLines(_ fh: FileHandle, each: @escaping (Data) -> Void, end: (() -> Void)? = nil) {
        DispatchQueue.global(qos: .utility).async {
            var buf = Data()
            while true {
                let chunk = fh.availableData
                if chunk.isEmpty { break }
                buf.append(chunk)
                while let nl = buf.firstIndex(of: 10) {
                    let l = Data(buf[buf.startIndex..<nl])
                    buf.removeSubrange(buf.startIndex...nl)
                    if !l.isEmpty { each(l) }
                }
            }
            if !buf.isEmpty { each(buf) }
            end?()
        }
    }
}

/// PB-122-int (D1, D4): what the app's holder (`SX3Service`) does with the one long-running worker, kept here so a check
/// can drive it without the app. It matches the answer of an op by its `id` (a timeout, an `error` with the id or the
/// worker's exit ends the wait, each exactly once), passes the progress, state, mode, pending and mirror events on, and
/// answers every `mode` event with `mode_ack`: the mode is written through `ModePorts.write` (the registry, on the main
/// actor in the app), read back through `ModePorts.read` (projects.json, off the main thread) and the value read is what
/// the ack says. An unknown project, an unknown word or a read-back that differs is acked `ok: false`, never left
/// unanswered (the worker waits 60 s and then fails the switch).
public final class SX3Hub: @unchecked Sendable {
    public enum Failure: Error, Equatable {
        case timeout, notRunning, exited, duplicateID
        /// The op has no answering event (`fetched`, `mode_ack`, the ops of protocol v1): use `send`.
        case noAnswer
        /// The worker answered the op with an `error` event.
        case refused(code: String, message: String)
    }

    public struct ModePorts {
        /// The local project slug of a server project id; nil when this Mac does not know it.
        public var slug: (String) async -> String?
        /// Writes `Project.storageMode` of the slug; false when the project is not in the registry.
        public var write: (String, StorageMode) async -> Bool
        /// The slug's mode as projects.json holds it now; nil when it cannot be read.
        public var read: (String) async -> StorageMode?
        public init(slug: @escaping (String) async -> String?, write: @escaping (String, StorageMode) async -> Bool,
                    read: @escaping (String) async -> StorageMode?) {
            self.slug = slug; self.write = write; self.read = read
        }
    }

    /// The events a screen follows (the published stream of the holder).
    public static func streamed(_ e: SX3Engine.Event) -> Bool {
        switch e {
        case .progress, .state, .mode, .pending, .mirror, .graphProgress: return true
        default: return false
        }
    }

    private let send: (SX3Engine.Command) -> Bool
    private let modePorts: ModePorts
    private let onUpdate: (SX3Engine.Event) -> Void
    private let lock = NSLock()
    private var waiting: [String: CheckedContinuation<SX3Engine.Event, Error>] = [:]
    /// The waiting ops that end with a `state` line (a real move, a switch).
    private var long = Set<String>()
    private var next = 0
    private let prefix: String

    /// `send` writes one op to the worker's stdin and says false when no worker runs.
    public init(idPrefix: String = String(UUID().uuidString.prefix(8)).lowercased(), send: @escaping (SX3Engine.Command) -> Bool,
                mode: ModePorts, onUpdate: @escaping (SX3Engine.Event) -> Void = { _ in }) {
        self.prefix = idPrefix; self.send = send; self.modePorts = mode; self.onUpdate = onUpdate
    }

    /// A new op id, unique in this app run.
    public func newID() -> String {
        lock.lock(); defer { lock.unlock() }
        next += 1
        return "\(prefix)-\(next)"
    }

    /// How many ops wait for their answer.
    public var waitingCount: Int { lock.lock(); defer { lock.unlock() }; return waiting.count }

    /// PB-461: the ops sent and not answered yet, with when they were sent. A timeout ends the caller's wait but the
    /// worker may still upload; only the op's answer (or the worker's exit) clears it.
    private var sent: [String: Date] = [:]

    /// PB-461: ops sent within `within` seconds that the worker has not answered (also those whose wait timed out). An
    /// older one is not counted, so a lost answer never holds the components' refresh for good.
    public func unanswered(within: TimeInterval, now: Date = Date()) -> Int {
        lock.lock(); defer { lock.unlock() }
        return sent.values.filter { now.timeIntervalSince($0) < within }.count
    }

    /// Sends the op and waits for the event with its id. `timeout` nil waits until the answer or the worker's exit (a
    /// move or a switch can take hours and pauses during a call).
    public func request(_ c: SX3Engine.Command, timeout: Double?) async throws -> SX3Engine.Event {
        guard let id = c.id, c.answered else { throw Failure.noAnswer }
        return try await withCheckedThrowingContinuation { (cont: CheckedContinuation<SX3Engine.Event, Error>) in
            lock.lock()
            if waiting[id] != nil { lock.unlock(); cont.resume(throwing: Failure.duplicateID); return }
            waiting[id] = cont
            sent[id] = Date()
            if c.longRunning { long.insert(id) }
            lock.unlock()
            guard send(c) else { answered(id); finish(id, .failure(Failure.notRunning)); return }
            if let timeout {
                DispatchQueue.global().asyncAfter(deadline: .now() + timeout) { [weak self] in self?.finish(id, .failure(Failure.timeout)) }
            }
        }
    }

    /// Ends one wait; false when it already ended (answered, timed out or failed).
    @discardableResult
    private func finish(_ id: String, _ r: Result<SX3Engine.Event, Error>) -> Bool {
        lock.lock()
        let cont = waiting.removeValue(forKey: id)
        long.remove(id)
        lock.unlock()
        guard let cont else { return false }
        cont.resume(with: r)
        return true
    }

    /// One event from the worker, with the id of its line.
    public func receive(id: String?, event e: SX3Engine.Event) {
        if case let .mode(p, m) = e {
            let ports = modePorts, send = self.send
            Task { _ = send(await SX3Hub.modeAck(project: p, mode: m, ports: ports)) }
        }
        if Self.streamed(e) { onUpdate(e) }
        // a worker that ends a move without the id: the one long op that waits is the one it ended
        if id == nil, case .state(let s, _, _) = e, s == "done" || s == "failed" {
            lock.lock(); let only = long.count == 1 ? long.first : nil; lock.unlock()
            if let only { answered(only); finish(only, .success(e)) }
            return
        }
        guard let id else { return }
        switch e {
        case .error(let code, let message): answered(id); finish(id, .failure(Failure.refused(code: code, message: message)))
        case .state(let s, _, _): if s == "done" || s == "failed" { answered(id); finish(id, .success(e)) }
        case .progress, .log, .needToken, .needsFetch, .ready, .mode, .graphProgress: break
        case .dryRun, .deletePlan, .deleted, .switchPlan, .pending, .fetchedItems, .mirror, .graph: answered(id); finish(id, .success(e))
        }
    }

    private func answered(_ id: String) { lock.lock(); sent[id] = nil; lock.unlock() }

    /// The worker ended: every wait fails (a restarted worker never answers an op it did not get).
    public func exited() {
        lock.lock()
        let all = waiting
        waiting = [:]
        long = []
        sent = [:]
        lock.unlock()
        for c in all.values { c.resume(throwing: Failure.exited) }
    }

    /// D4: the answer to `mode{project, mode}`.
    public static func modeAck(project: String, mode wireMode: String, ports: ModePorts) async -> SX3Engine.Command {
        guard let slug = await ports.slug(project) else { return .modeAck(project: project, mode: wireMode, ok: false) }
        var wrote = false
        let want = SX3Engine.mode(wire: wireMode)
        if let want { wrote = await ports.write(slug, want) }
        let now = await ports.read(slug)
        return .modeAck(project: project, mode: now.map(SX3Engine.wire) ?? wireMode, ok: wrote && now != nil && now == want)
    }
}

/// PB-122-int D5: the server project id of each local project (from `POST /v1/projects`), both ways. The app's resolver
/// (`SX3Service.serverProjectID(for:)`) fills it; `ServerPrep` may read it synchronously; a sign-out clears it.
public final class SX3ProjectIDs: @unchecked Sendable {
    public static let shared = SX3ProjectIDs()
    private let lock = NSLock()
    private var bySlug: [String: String] = [:]
    public init() {}

    public func remember(slug: String, id: String) {
        guard !slug.isEmpty, !id.isEmpty else { return }
        lock.lock(); defer { lock.unlock() }
        for (s, v) in bySlug where v == id && s != slug { bySlug[s] = nil }
        bySlug[slug] = id
    }

    public func id(slug: String) -> String? { lock.lock(); defer { lock.unlock() }; return bySlug[slug] }

    public func slug(id: String) -> String? {
        lock.lock(); defer { lock.unlock() }
        return bySlug.first { $0.value == id }?.key
    }

    public func clear() { lock.lock(); bySlug = [:]; lock.unlock() }

    /// The cached id, else `register()` once and remember its answer.
    public func resolve(slug: String, register: () async throws -> String) async throws -> String {
        if let id = id(slug: slug) { return id }
        let id = try await register()
        remember(slug: slug, id: id)
        return id
    }
}
