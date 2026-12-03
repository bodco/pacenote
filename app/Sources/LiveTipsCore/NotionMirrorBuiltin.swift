import Foundation

/// PB-167 (owner, 02.12): the Notion mirror is built into Pacenote. The app runs the bundled notion-mirror/mirror.py
/// itself, with its config, state and logs in the app's own folder (Application Support/<app>/notion-mirror), the
/// Notion connection the app already has, at background priority, and never while a call, a preparation or a Meeting
/// Sheet build runs. No launchd job and no tool folder. These are the pure rules; NotionMirrorService does the I/O.
public enum NotionMirrorBuiltin {
    /// The folder inside the app's support folder.
    public static let folder = "notion-mirror"
    /// The built-in run's own result, next to its config. The person's old job may still write the shared
    /// MIRROR_STATUS.md, so the Settings row and the schedule read this file, not that one.
    public static let lastRunFile = "last-run.json"
    /// The config's "managed_by" value of a mirror the app runs (kept from M1, so older managed configs still count).
    public static let managedBy = "live-tips"
    /// Every 2 hours from 7:00 to 21:59 local time, as before.
    public static let every: TimeInterval = 2 * 3600
    public static let hours = 7...21
    /// The line mirror.py prints when its lock is held; the run did nothing.
    public static let lockedLine = "another run is in progress"

    // MARK: schedule and pause

    /// A call (the recorder runs, records, waits for the other side or loads its model), a preparation or a Meeting
    /// Sheet build. The same reasons hold project memory in PB-166 and the AI usage probe.
    public static func busy(callRunning: Bool, engineState: String, preparation: Bool, meetingSheet: Bool) -> Bool {
        callRunning || ["recording", "standby", "loading_model"].contains(engineState) || preparation || meetingSheet
    }

    /// A scheduled run is due: never ran, or the last built-in run finished `every` ago, inside the day hours.
    public static func due(now: Date, lastFinished: Date?, hour: Int) -> Bool {
        guard hours.contains(hour) else { return false }
        guard let t = lastFinished else { return true }
        return now.timeIntervalSince(t) >= every || now < t
    }

    public enum Signal: Equatable, Sendable { case stop, cont }

    /// SIGSTOP when a busy reason starts while the mirror runs, SIGCONT when the last one ends; nil = no change.
    public static func signal(paused: Bool, busy: Bool) -> Signal? {
        if busy && !paused { return .stop }
        if !busy && paused { return .cont }
        return nil
    }

    // MARK: moving a mirror in

    /// The config of a mirror the person ran with their own job (or the app ran from <work>/Tools), as the built-in
    /// config: every database, folder and option kept; the token comes from the app's Notion connection (never a
    /// secrets file); the folder is the app's work folder.
    public static func imported(_ ext: [String: Any], workRoot: String) -> [String: Any] {
        var c = ext
        c["work_root"] = workRoot
        c["secrets_file"] = ""
        c["token_env"] = ""
        c["managed_by"] = managedBy
        return c
    }

    /// The work folder of a config differs from the app's (after ~ is expanded and a trailing / dropped).
    public static func workRootDiffers(_ cfg: [String: Any], appWorkRoot: String) -> Bool {
        func norm(_ s: String) -> String {
            var t = (s as NSString).expandingTildeInPath
            while t.count > 1 && t.hasSuffix("/") { t.removeLast() }
            return t
        }
        guard let w = cfg["work_root"] as? String, !w.isEmpty else { return false }
        return norm(w) != norm(appWorkRoot)
    }

    /// The Notion data sources a run reads, with their config names: Projects and the databases of a projects-layout
    /// config, or Pacenote's databases in Pacenote mode. Keys starting with "_" are internal; ids repeat once.
    public static func dataSources(_ cfg: [String: Any]) -> [(name: String, id: String)] {
        var out: [(name: String, id: String)] = []
        var seen = Set<String>()
        func add(_ n: String, _ v: Any?) {
            guard let id = (v as? String)?.trimmingCharacters(in: .whitespaces), !id.isEmpty, !n.hasPrefix("_"),
                  seen.insert(id).inserted else { return }
            out.append((n, id))
        }
        if NotionMirrorPacenote.mode(cfg) == "pacenote" {
            let dbs = ((cfg["pacenote"] as? [String: Any])?["databases"] as? [String: Any]) ?? [:]
            for k in dbs.keys.sorted() { add(k, dbs[k]) }
        } else {
            add("projects", cfg["projects_ds"])
            let dbs = (cfg["databases"] as? [String: Any]) ?? [:]
            for k in dbs.keys.sorted() { add(k, dbs[k]) }
        }
        return out
    }

    /// The data sources the run takes from the Projects schema (mirror.py linked_databases): the relation named by
    /// `relation_workspace` (Workspaces) and a relation whose name ends in "inbox". Check reads them too, so a hidden
    /// Inbox is found before its pages would be marked lost. Configured ids are not repeated.
    public static func linkedSources(_ cfg: [String: Any], projectsSchema: [String: Any]) -> [(name: String, id: String)] {
        let known = Set(dataSources(cfg).map { $0.id })
        let wsRel = (cfg["relation_workspace"] as? String) ?? ""
        let dbs = (cfg["databases"] as? [String: Any]) ?? [:]
        var out: [(name: String, id: String)] = []
        let props = (projectsSchema["properties"] as? [String: Any]) ?? [:]
        for name in props.keys.sorted() {
            guard let p = props[name] as? [String: Any], (p["type"] as? String) == "relation",
                  let ds = (p["relation"] as? [String: Any])?["data_source_id"] as? String, !ds.isEmpty,
                  !known.contains(ds), !out.contains(where: { $0.id == ds }) else { continue }
            if !wsRel.isEmpty && name == wsRel && dbs["_workspaces"] == nil {
                out.append(("workspaces", ds))
            } else if name.trimmingCharacters(in: .whitespaces).lowercased().hasSuffix("inbox") && dbs["inbox"] == nil {
                out.append(("inbox", ds))
            }
        }
        return out
    }

    public enum Preflight: Equatable, Sendable {
        case ok
        case noToken
        case auth                  // the connection is refused
        case offline
        case notVisible([String])  // config names of the databases the connection cannot see
        case other(Int)
    }

    /// Check: one read of every data source with the app's Notion connection. A database it cannot see (403/404)
    /// would be marked lost by the run and leave project memory (PB-88), so the move is refused and they are named.
    public static func preflight(_ results: [(name: String, code: Int)]) -> Preflight {
        if results.contains(where: { $0.code == 401 }) { return .auth }
        let hidden = results.filter { $0.code == 403 || $0.code == 404 }.map(\.name)
        if !hidden.isEmpty { return .notVisible(hidden) }
        if !results.isEmpty && results.allSatisfy({ $0.code == 0 }) { return .offline }
        if let bad = results.first(where: { $0.code == 0 || $0.code >= 300 }) { return .other(bad.code) }
        return .ok
    }

    // MARK: the result of a run

    public struct LastRun: Equatable, Sendable {
        /// "OK", "PARTIAL", "FAILED" or "SKIPPED" (another run held the lock).
        public var result: String
        public var finishedAt: Date?
        public var pages: Int?
        public var errors: [String]
        public var mode: String
        public init(result: String, finishedAt: Date?, pages: Int? = nil, errors: [String] = [], mode: String = "") {
            self.result = result; self.finishedAt = finishedAt; self.pages = pages; self.errors = errors; self.mode = mode
        }

        public var json: [String: Any] {
            var o: [String: Any] = ["result": result, "errors": errors, "mode": mode]
            if let t = finishedAt { o["finished_at"] = t.timeIntervalSince1970 }
            if let p = pages { o["pages"] = p }
            return o
        }

        public static func decode(_ data: Data?) -> LastRun? {
            guard let d = data, let o = try? JSONSerialization.jsonObject(with: d) as? [String: Any],
                  let r = o["result"] as? String else { return nil }
            return LastRun(result: r, finishedAt: (o["finished_at"] as? Double).map { Date(timeIntervalSince1970: $0) },
                           pages: o["pages"] as? Int, errors: (o["errors"] as? [String]) ?? [], mode: (o["mode"] as? String) ?? "")
        }

        /// "ok", "partial", "failed", "skipped", "stale" (OK but older than 24 h).
        public func health(now: Date = ShotDemo.now) -> String {
            switch result.uppercased() {
            case "OK":
                guard let t = finishedAt else { return "failed" }
                return now.timeIntervalSince(t) > 24 * 3600 ? "stale" : "ok"
            case let r where r.hasPrefix("PARTIAL"): return "partial"
            case "SKIPPED": return "skipped"
            default: return "failed"
            }
        }
    }

    /// What a finished run of the built-in mirror means. A status written before the run started belongs to an earlier
    /// run (or the old job), so a run that wrote none failed; the lock line means nothing ran.
    public static func outcome(exit: Int32, output: String, status: MirrorStatus, startedAt: Date, finishedAt: Date) -> LastRun {
        if output.contains(lockedLine) { return LastRun(result: "SKIPPED", finishedAt: finishedAt) }
        let fresh = status.lastRunUTC.map { $0 >= startedAt.addingTimeInterval(-5) } ?? false
        if fresh {
            let r = status.result.uppercased()
            var res = r.hasPrefix("PARTIAL") ? "PARTIAL" : (r == "OK" ? "OK" : "FAILED")
            if res == "OK" && exit != 0 { res = "FAILED" }
            return LastRun(result: res, finishedAt: finishedAt, pages: status.pages, errors: status.errors, mode: status.mode)
        }
        let last = output.split(separator: "\n").map { $0.trimmingCharacters(in: .whitespaces) }.last { !$0.isEmpty } ?? ""
        return LastRun(result: "FAILED", finishedAt: finishedAt, errors: [last.isEmpty ? "exit \(exit)" : String(last.prefix(300))])
    }

    /// Why a run never started. Each one is written as a FAILED last run, so the Settings row says why instead of
    /// keeping the last good "updated X ago" until it turns stale (a Python inside a moved folder fails every time).
    public enum NotStarted: Equatable, Sendable {
        case noToken
        case noConfig
        case noScript
        case noPython(String)       // the Python path the app tried
        case cannotStart(String)    // Process.run() threw: its message
    }

    /// The marker lines of a run that never started; plain() turns them into words.
    public static let noScriptLine = "notion-mirror script missing from the app"
    public static let noPythonLine = "python not found: "
    public static let cannotStartLine = "could not start the mirror: "

    /// A FAILED last run for a run that never started. Its finish time feeds due(), so the schedule tries again
    /// 2 hours later (Run now works at once), not every 10 minutes.
    public static func notStarted(_ why: NotStarted, at t: Date) -> LastRun {
        let e: String
        switch why {
        case .noToken: e = "no Notion token"
        case .noConfig: e = "config.json missing"
        case .noScript: e = noScriptLine
        case .noPython(let p): e = noPythonLine + p
        case .cannotStart(let m): e = cannotStartLine + m
        }
        return LastRun(result: "FAILED", finishedAt: t, errors: [e])
    }

    // MARK: plain words

    public struct Plain: Equatable, Sendable {
        public var key: String
        public var args: [String: String]
        public init(_ key: String, _ args: [String: String] = [:]) { self.key = key; self.args = args }
    }

    /// One error line of MIRROR_STATUS.md ("tasks: HTTP 403: ...", "tasks 1a2b3c4d: write failed: ...") or of the
    /// run's output, as an i18n key with its arguments. The raw line stays in the mirror log.
    public static func plain(_ raw: String) -> Plain {
        let m = raw.lowercased()
        let head = raw.split(separator: ":", maxSplits: 1).first.map(String.init) ?? ""
        let db = head.split(separator: " ").first.map(String.init) ?? head
        func code(_ c: String) -> Bool { m.contains("http \(c)") }
        // a run that never started: matched first, the line carries a path or a system message
        if raw.hasPrefix(noPythonLine) { return Plain("nmb.err.python", ["path": String(raw.dropFirst(noPythonLine.count))]) }
        if raw.hasPrefix(noScriptLine) { return Plain("nm.noMirror") }
        if raw.hasPrefix(cannotStartLine) { return Plain("nmb.err.start", ["text": String(raw.dropFirst(cannotStartLine.count).prefix(160))]) }
        if m.contains("no notion token") { return Plain("nmb.err.noToken") }
        if code("401") { return Plain("nmb.err.auth") }
        if code("403") || code("404") || m.contains("no projects database visible") {
            return Plain("nmb.err.noAccess", ["db": m.contains("no projects database") ? "projects" : db])
        }
        if code("429") { return Plain("nmb.err.rate") }
        if m.range(of: #"http 5\d\d"#, options: .regularExpression) != nil { return Plain("nmb.err.notion") }
        if code("0") || m.contains("urlopen error") || m.contains("timed out") || m.contains("nodename nor servname") {
            return Plain("nmb.err.offline")
        }
        if m.contains("write failed") || m.contains("permission denied") || m.contains("operation not permitted")
            || m.contains("read-only file system") || m.contains("no space left") {
            return Plain("nmb.err.disk")
        }
        if m.contains("path collision") { return Plain("nmb.err.collision", ["db": db]) }
        if m.contains("config.json missing") { return Plain("nmb.err.config") }
        return Plain("nmb.err.other", ["text": String(raw.prefix(160))])
    }

    /// The distinct plain errors of a run, in order, at most `limit`.
    public static func plainErrors(_ raw: [String], limit: Int = 3) -> [Plain] {
        var out: [Plain] = []
        for r in raw {
            let p = plain(r)
            if !out.contains(p) { out.append(p) }
            if out.count == limit { break }
        }
        return out
    }
}
