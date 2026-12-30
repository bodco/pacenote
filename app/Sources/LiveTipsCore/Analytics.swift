import CryptoKit
import Foundation

/// 0.19.0 (S4, D43, spec research/pacenote-analytics-spec-2026-11-17.md 3, 4, 9, 11.3): product analytics v2 in the
/// app. Events are checked against the catalog (rules/analytics.yaml, embedded as AnalyticsCatalogData) exactly as the
/// server checks them: an unknown event is dropped, a parameter of the wrong type loses only itself, and there is no
/// free string type. Each event gets a time to the second, a session (new at launch and after 30 minutes without an
/// event) and its number in the session. Events wait in a queue on disk and go every hour and at quit: signed in to
/// POST /v1/telemetry/events (Bearer), else to the anonymous POST /v1/telemetry/batch. A batch leaves the queue only
/// after 200 or 202 (never re-packed: the server is idempotent per batch, not per event). D45: an organization whose
/// signed policy is `on` gets its events even when the personal switch is off. The local UsageLog (schema 1) stays.
public enum Analytics {
    // MARK: the catalog

    public struct Catalog {
        public let types: [String: [String: Any]]
        public let enums: [String: [String]]
        public let screens: [String: [String]]
        public let actions: Set<String>
        public let events: [String: [String: String]]
        public let values: [String: [String]]
    }

    public static let catalog: Catalog = parse(AnalyticsCatalogData.json)
    public static var catalogSHA256: String { AnalyticsCatalogData.sourceSHA256 }

    static func parse(_ json: String) -> Catalog {
        let o = ((try? JSONSerialization.jsonObject(with: Data(json.utf8))) as? [String: Any]) ?? [:]
        return Catalog(types: (o["types"] as? [String: [String: Any]]) ?? [:], enums: (o["enums"] as? [String: [String]]) ?? [:],
                       screens: (o["screens"] as? [String: [String]]) ?? [:], actions: Set((o["actions"] as? [String]) ?? []),
                       events: (o["events"] as? [String: [String: String]]) ?? [:], values: (o["values"] as? [String: [String]]) ?? [:])
    }

    static func isBool(_ v: Any) -> Bool { (v as? NSNumber).map { CFGetTypeID($0) == CFBooleanGetTypeID() } ?? false }
    static func int(_ v: Any) -> Int? {
        guard let n = v as? NSNumber, !isBool(v), CFNumberIsFloatType(n) == false else { return nil }
        return n.intValue
    }

    /// The server's check_value, the same rules: true when `v` is a value of the parameter's type.
    public static func valid(_ event: String, _ param: String, _ type: String, _ v: Any, scr: String?) -> Bool {
        let cat = catalog
        guard let t = cat.types[type] else { return (v as? String).map { (cat.enums[type] ?? []).contains($0) } ?? false }
        switch t["kind"] as? String {
        case "bool": return isBool(v)
        case "int":
            guard let i = int(v), let lo = t["min"] as? Int, let hi = t["max"] as? Int else { return false }
            return lo <= i && i <= hi
        case "enum": return (v as? String).map { ((t["values"] as? [String]) ?? []).contains($0) } ?? false
        case "pattern", "code":
            guard let s = v as? String, let re = t["re"] as? String,
                  s.range(of: re, options: .regularExpression) == s.startIndex..<s.endIndex else { return false }
            if let closed = cat.values["\(event).\(param)"] { return closed.contains(s) }
            return true
        case "list":
            guard let s = v as? String else { return false }
            switch t["of"] as? String {
            case "screens": return cat.screens[s] != nil
            case "screens.sub": return scr.map { (cat.screens[$0] ?? []).contains(s) } ?? false
            case "actions": return cat.actions.contains(s)
            default: return false
            }
        default: return false
        }
    }

    /// The parameters that pass, and how many were dropped. nil: the event itself is not sent (unknown, or a screen
    /// event without a known screen).
    public static func clean(_ e: String, _ p: [String: Any], scr: String?) -> (p: [String: Any], dropped: Int)? {
        guard let spec = catalog.events[e] else { return nil }
        if let s = scr, catalog.screens[s] == nil { return nil }
        if ["screen_view", "action"].contains(e) && scr == nil { return nil }
        var out: [String: Any] = [:], dropped = 0
        for (k, v) in p {
            guard let type = spec[k], valid(e, k, type, v, scr: scr) else { dropped += 1; continue }
            out[k] = v
        }
        return (out, dropped)
    }

    // MARK: events and sessions

    public struct Event: Equatable {
        public var e: String
        public var t: Date
        public var s: String
        public var seq: Int
        public var scr: String?
        public var p: [String: Any]
        public var ms: Int?
        public var o: String?
        public init(e: String, t: Date, s: String, seq: Int, scr: String?, p: [String: Any], ms: Int?, o: String?) {
            self.e = e; self.t = t; self.s = s; self.seq = seq; self.scr = scr; self.p = p; self.ms = ms; self.o = o
        }
        public static func == (a: Event, b: Event) -> Bool {
            a.e == b.e && a.t == b.t && a.s == b.s && a.seq == b.seq && a.scr == b.scr && a.ms == b.ms && a.o == b.o
                && NSDictionary(dictionary: a.p).isEqual(to: b.p)
        }
        public var json: [String: Any] {
            var o: [String: Any] = ["e": e, "t": Analytics.time(t), "s": s, "seq": seq]
            if let scr { o["scr"] = scr }
            if !p.isEmpty { o["p"] = p }
            if let ms { o["ms"] = ms }
            if let org = self.o { o["o"] = org }
            return o
        }
    }

    public static func time(_ d: Date) -> String {
        let f = ISO8601DateFormatter(); f.formatOptions = [.withInternetDateTime]; f.timeZone = TimeZone(identifier: "UTC")
        return f.string(from: d)
    }

    /// Session rule (spec 3.4): a new session at launch and after 30 minutes without an event; `seq` from 1.
    public struct Sessions {
        public private(set) var id = ""
        public private(set) var seq = 0
        public private(set) var last: Date?
        public private(set) var started: Date?
        public static let idle: TimeInterval = 30 * 60
        public init() {}
        public mutating func launch(now: Date) { id = UUID().uuidString.lowercased(); seq = 0; last = now; started = now }
        public mutating func next(now: Date) -> (s: String, seq: Int) {
            if id.isEmpty || last.map({ now.timeIntervalSince($0) > Self.idle }) ?? true || seq >= 1_000_000 {
                id = UUID().uuidString.lowercased(); seq = 0; started = now
            }
            seq += 1; last = now
            return (id, seq)
        }
    }

    // MARK: D45: which events may go

    /// The personal switch covers everything except work in an organization whose signed policy is `on`
    /// (`usage_analytics`): those events go even with the switch off. Events without an organization belong to the
    /// person's default organization (D36), as the server reads them.
    public static func mayGo(o: String?, defaultOrg: String?, personalOn: Bool, orgPolicy: [String: String]) -> Bool {
        if personalOn { return true }
        guard let org = (o ?? defaultOrg)?.lowercased() else { return false }
        return orgPolicy[org] == "on"
    }

    // MARK: the batch

    public struct Header: Equatable {
        public var install: String
        public var machine: String?
        public var appVersion: String
        public var build: String?
        public var osVersion: String
        public var arch: String
        public var uiLang: String
        public var rulesVersion: String?
        public init(install: String, machine: String?, appVersion: String, build: String?, osVersion: String, arch: String,
                    uiLang: String, rulesVersion: String?) {
            self.install = install; self.machine = machine; self.appVersion = appVersion; self.build = build
            self.osVersion = osVersion; self.arch = arch; self.uiLang = uiLang; self.rulesVersion = rulesVersion
        }
    }

    static let versionRE = #"^\d{1,3}(\.\d{1,3}){0,3}$"#
    static func versionOr(_ s: String?, _ fallback: String?) -> String? {
        guard let s, s.range(of: versionRE, options: .regularExpression) != nil else { return fallback }
        return s
    }

    /// A batch body the server's validate_header takes: a dev build ("dev") reads 0.0.0, a language other than en/uk
    /// reads en, an unknown arch arm64.
    public static func body(_ h: Header, batch: String, events: [[String: Any]], sentAt: Date) -> [String: Any] {
        var o: [String: Any] = ["schema": 2, "batch": batch, "install": h.install, "app_version": versionOr(h.appVersion, "0.0.0")!,
                                "os_version": versionOr(h.osVersion, "14.0")!, "arch": ["arm64", "x86_64"].contains(h.arch) ? h.arch : "arm64",
                                "ui_lang": ["en", "uk"].contains(h.uiLang) ? h.uiLang : "en", "sent_at": time(sentAt), "events": events]
        if let m = h.machine, m.range(of: "^[0-9a-f]{64}$", options: .regularExpression) != nil { o["machine"] = m }
        if let b = h.build, b.range(of: "^[0-9A-Za-z.]{1,20}$", options: .regularExpression) != nil { o["build"] = b }
        if let r = versionOr(h.rulesVersion, nil) { o["rules_version"] = r }
        return o
    }

    /// The Mac's id for the header and for sign-in (`device.machine`, spec 3.1): SHA-256 of the hardware UUID with
    /// Pacenote's salt, lower-case hex. The server hashes it once more before keeping it.
    public static func machine(platformUUID: String) -> String? {
        let u = platformUUID.trimmingCharacters(in: .whitespacesAndNewlines).uppercased()
        guard !u.isEmpty else { return nil }
        return SHA256.hash(data: Data(("pacenote-mac:v1:" + u).utf8)).map { String(format: "%02x", $0) }.joined()
    }

    /// What an answer means for a batch in the queue. `skip` (PB-199): this batch is refused for good by a 4xx other than
    /// 400/413 (403, 404, 405, 410, 422): it stays for a later app version, but the newer batches go on.
    public enum Outcome: Equatable { case done, retry, drop, skip }
    public static func outcome(status: Int) -> Outcome {
        switch status {
        case 200, 202: return .done           // taken, or a duplicate of one taken
        case 400, 413: return .drop           // the server will never take it: do not loop on it
        case 403, 404, 405, 410, 422: return .skip
        default: return .retry                // 0 (offline), 401 (signed out: goes again after sign-in), 429, 5xx
        }
    }

    /// PB-199: a skipped batch is kept at most 14 days (its file name starts with the seal time in ms).
    public static func stale(fileName: String, now: Date) -> Bool {
        guard let ms = Double(fileName.prefix(13)) else { return false }
        return now.timeIntervalSince1970 - ms / 1000 > 14 * 86400
    }

    /// PB-199 (AC4): the app.log line for one send. Host only: never the path, a query, a token or the payload.
    public static func sendLine(route: String, url: URL, status: Int, events: Int) -> String {
        "telemetry send: host=\(url.host ?? "?") route=\(route) status=\(status) events=\(events)"
    }

    /// The wait before the next try after `failures` failed sends in a row: 1, 2, 4 ... minutes, at most 1 hour.
    public static func backoff(failures: Int) -> TimeInterval { min(3600, 60 * pow(2, Double(max(0, failures - 1)))) }

    /// PB-338: how long to wait after a refused send. `Retry-After` (seconds, or an HTTP date) wins, kept between 1 minute
    /// and 6 hours; a 429 without it waits an hour (what the server asks); any other failure keeps the 1, 2, 4 ... minutes.
    public static func retryWait(status: Int, retryAfter: String?, failures: Int, now: Date = Date()) -> TimeInterval {
        let raw = retryAfter?.trimmingCharacters(in: .whitespaces) ?? ""
        var secs: TimeInterval?
        if let n = Double(raw), n >= 0 { secs = n }
        else if !raw.isEmpty {
            let f = DateFormatter(); f.locale = Locale(identifier: "en_US_POSIX"); f.timeZone = TimeZone(identifier: "GMT")
            f.dateFormat = "EEE, dd MMM yyyy HH:mm:ss zzz"
            if let d = f.date(from: raw) { secs = d.timeIntervalSince(now) }
        }
        if let secs { return min(max(secs, 60), 6 * 3600) }
        return status == 429 ? 3600 : backoff(failures: failures)
    }

    /// PB-338: what triggers a send. Sign-in sends nothing (its events go with the next batch, one request per route
    /// instead of two at every account switch); the organizations notice sends at most every 10 minutes.
    public static func flushWanted(why: String, sinceLastSend: TimeInterval) -> Bool {
        switch why {
        case "sign_in": return false
        case "orgs": return sinceLastSend >= 600
        default: return true
        }
    }

    /// PB-338: a signed-in batch belongs to the account that made its events. `foreign` = tagged with another account
    /// than the one signed in now (or none is signed in): it waits, is never sent with this token and is never judged
    /// by this account's consent. Untagged batches (made before this change) keep the old rules.
    public static func foreign(owner: String?, current: String?) -> Bool {
        guard let o = owner, !o.isEmpty else { return false }
        return o != (current ?? "")
    }

    /// May this batch go now? Anonymous batches always; signed-in ones when signed in and not another account's.
    public static func canSend(route: String, owner: String?, signedIn: Bool, current: String?) -> Bool {
        route != "events" || (signedIn && !foreign(owner: owner, current: current))
    }

    /// PB-338 (AC3): the log line for what waits. Counts and the wait only: never an id, an account or a payload.
    public static func waitingLine(batches: Int, events: Int, holdUntil: Date?, now: Date) -> String {
        var l = "telemetry queue: waiting events=\(events) batches=\(batches)"
        if let h = holdUntil, h > now { l += " hold_s=\(Int(h.timeIntervalSince(now).rounded(.up)))" }
        return l
    }

    public static let maxEvents = 5000
    public static let maxBytes = 480 * 1024        // under the server's 512 KiB with room for the header
    public static let maxQueueBytes = 30 * 1024 * 1024
    public static let sendEvery: TimeInterval = 3600

    /// Cuts events into batches the server takes (count and size).
    public static func chunks(_ events: [[String: Any]]) -> [[[String: Any]]] {
        var out: [[[String: Any]]] = [], cur: [[String: Any]] = [], size = 0
        for e in events {
            let n = ((try? JSONSerialization.data(withJSONObject: e)) ?? Data()).count + 1
            if !cur.isEmpty && (cur.count >= maxEvents || size + n > maxBytes) { out.append(cur); cur = []; size = 0 }
            cur.append(e); size += n
        }
        if !cur.isEmpty { out.append(cur) }
        return out
    }

    // MARK: the queue on disk

    /// <app root>/usage/queue: `open.jsonl` collects events as they happen; sealing turns it into batch files
    /// (`<time>-<batch>.json`, the body as it will go, with its route) that stay until the server took them. Over 30 MB
    /// the oldest batches go first.
    public struct Queue {
        public let dir: URL
        public init(dir: URL) { self.dir = dir }
        var openFile: URL { dir.appendingPathComponent("open.jsonl") }

        public func append(_ e: Event, signedIn: Bool, owner: String? = nil) {
            try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
            var line = e.json; line["_auth"] = signedIn
            if signedIn, let owner, !owner.isEmpty { line["_own"] = owner }       // PB-338: the account that made it
            guard let d = try? JSONSerialization.data(withJSONObject: line) else { return }
            if let h = try? FileHandle(forWritingTo: openFile) {
                h.seekToEndOfFile(); h.write(d); h.write(Data("\n".utf8)); try? h.close()
            } else {
                try? (d + Data("\n".utf8)).write(to: openFile, options: .atomic)
            }
        }

        /// The open events become batch files, split by route (signed in or anonymous), then the open file goes.
        public func seal(_ h: Header, now: Date) -> Int {
            guard let t = try? String(contentsOf: openFile, encoding: .utf8), !t.isEmpty else { return 0 }
            var signed: [String: [[String: Any]]] = [:], anon: [[String: Any]] = []     // signed: by owner ("" = untagged)
            var order: [String] = []
            for ln in t.split(separator: "\n") {
                guard var o = (try? JSONSerialization.jsonObject(with: Data(ln.utf8))) as? [String: Any] else { continue }
                let auth = (o.removeValue(forKey: "_auth") as? Bool) == true
                let own = (o.removeValue(forKey: "_own") as? String) ?? ""
                if auth {
                    if signed[own] == nil { order.append(own) }
                    signed[own, default: []].append(o)
                } else { o.removeValue(forKey: "o"); anon.append(o) }
            }
            var n = 0
            let stamp = String(format: "%013.0f", now.timeIntervalSince1970 * 1000)
            var groups: [(String, String, [[String: Any]])] = order.map { ("events", $0, signed[$0] ?? []) }
            groups.append(("batch", "", anon))
            for (route, owner, evs) in groups {
                for c in chunks(evs) {
                    let id = UUID().uuidString.lowercased()
                    var file: [String: Any] = ["route": route, "body": body(h, batch: id, events: c, sentAt: now)]
                    if !owner.isEmpty { file["owner"] = owner }          // PB-338: beside the body, never in what is sent
                    if let d = try? JSONSerialization.data(withJSONObject: file) {
                        try? d.write(to: dir.appendingPathComponent("\(stamp)-\(id).json"), options: .atomic); n += 1
                    }
                }
            }
            try? FileManager.default.removeItem(at: openFile)
            trim()
            return n
        }

        /// Batch files, oldest first.
        public var batches: [URL] {
            ((try? FileManager.default.contentsOfDirectory(at: dir, includingPropertiesForKeys: [.fileSizeKey])) ?? [])
                .filter { $0.pathExtension == "json" }.sorted { $0.lastPathComponent < $1.lastPathComponent }
        }

        public func read(_ u: URL) -> (route: String, body: [String: Any], owner: String)? {
            guard let d = try? Data(contentsOf: u), let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any],
                  let r = o["route"] as? String, let b = o["body"] as? [String: Any] else { return nil }
            return (r, b, (o["owner"] as? String) ?? "")
        }

        // MARK: PB-338: the server's "not before" kept on disk (survives a restart and clear())

        /// A sibling of the queue folder (not a .json file in it, so `batches` never lists it and `clear()` keeps it).
        var holdFile: URL { URL(fileURLWithPath: dir.path + ".hold") }
        public func holdUntil(now: Date) -> Date? {
            guard let t = try? String(contentsOf: holdFile, encoding: .utf8),
                  let s = Double(t.trimmingCharacters(in: .whitespacesAndNewlines)) else { return nil }
            let d = Date(timeIntervalSince1970: s)
            if d <= now { try? FileManager.default.removeItem(at: holdFile); return nil }
            return d
        }
        public func hold(until: Date) {
            try? FileManager.default.createDirectory(at: dir.deletingLastPathComponent(), withIntermediateDirectories: true)
            try? String(format: "%.0f", until.timeIntervalSince1970).write(to: holdFile, atomically: true, encoding: .utf8)
        }

        /// What waits: sealed batches and the events in them.
        public func waiting() -> (batches: Int, events: Int) {
            let bs = batches
            return (bs.count, bs.reduce(0) { $0 + (((read($1)?.body["events"]) as? [Any])?.count ?? 0) })
        }

        public enum Step: Equatable { case next, stop(TimeInterval) }
        /// PB-338: applies the server's answer to one sealed batch. Taken (200, 202) or refused for good (400, 413): the
        /// file goes. Refused for now (401, 429, 5xx, offline): the file and its batch id stay untouched, so the next try
        /// is the same batch (the server takes a repeat once) and `stop` says how long to wait; `Retry-After` is written
        /// to disk. Refused by this server version (403 ...): stays up to 14 days, the newer ones go on.
        public func settle(_ u: URL, status: Int, retryAfter: String?, failures: Int, now: Date) -> Step {
            switch Analytics.outcome(status: status) {
            case .done, .drop: remove(u); return .next
            case .skip:
                if Analytics.stale(fileName: u.lastPathComponent, now: now) { remove(u) }
                return .next
            case .retry:
                let w = Analytics.retryWait(status: status, retryAfter: retryAfter, failures: failures, now: now)
                if status == 429 || retryAfter != nil { hold(until: now.addingTimeInterval(w)) }
                return .stop(w)
            }
        }

        public func remove(_ u: URL) { try? FileManager.default.removeItem(at: u) }

        /// Everything goes (the switch off with no organization asking for it).
        public func clear() { try? FileManager.default.removeItem(at: dir) }

        /// Keeps only the sealed events `keep` says yes to (route "events" or "batch", the event); a batch left empty
        /// goes. Used after sign-out (nothing of the old account goes with the next one's token) and when the switch
        /// goes off while an organization keeps analytics on (only that organization's events stay). Seal first.
        @discardableResult
        public func filter(_ keep: (_ route: String, _ event: [String: Any]) -> Bool) -> Int {
            filter { r, _, e in keep(r, e) }
        }

        /// PB-338: the same with the batch's owner ("" = untagged), so a consent rule can leave another account's alone.
        @discardableResult
        public func filter(_ keep: (_ route: String, _ owner: String, _ event: [String: Any]) -> Bool) -> Int {
            var dropped = 0
            for u in batches {
                guard let d = try? Data(contentsOf: u), var f = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any],
                      let r = f["route"] as? String, var b = f["body"] as? [String: Any] else { remove(u); continue }
                let own = (f["owner"] as? String) ?? ""
                let evs = (b["events"] as? [[String: Any]]) ?? []
                let kept = evs.filter { keep(r, own, $0) }
                dropped += evs.count - kept.count
                if kept.isEmpty { remove(u); continue }
                if kept.count == evs.count { continue }
                b["events"] = kept; f["body"] = b
                if let out = try? JSONSerialization.data(withJSONObject: f) { try? out.write(to: u, options: .atomic) }
            }
            return dropped
        }

        func trim() {
            var all = batches.map { ($0, (try? $0.resourceValues(forKeys: [.fileSizeKey]).fileSize) ?? 0) }
            var total = all.reduce(0) { $0 + $1.1 }
            while total > maxQueueBytes, !all.isEmpty { let (u, s) = all.removeFirst(); remove(u); total -= s }
        }
    }

    // MARK: buckets (counts that could tell a person apart go as ranges, spec 4)

    public static func bucket(_ n: Int) -> String {
        switch n { case ..<1: return "0"; case 1: return "1"; case 2...5: return "2-5"; case 6...20: return "6-20"; case 21...100: return "21-100"; default: return "100+" }
    }
    public static func bucketPct(_ p: Double) -> String { p < 25 ? "0-25" : p < 50 ? "25-50" : p < 75 ? "50-75" : "75-100" }

    // MARK: S4 part 2: values as the catalog has them

    /// A code value as the catalog lists it: camelCase to snake_case, anything outside [a-z0-9_] to "_", at most 40
    /// ("onYou" -> "on_you", "prevSlide" -> "prev_slide"). Only for fixed values from the code, never for text.
    public static func snake(_ s: String) -> String {
        var out = ""
        for ch in s {
            if ch.isUppercase, !out.isEmpty, out.last != "_" { out.append("_") }
            let c = Character(ch.lowercased())
            out.append(c.isASCII && (c.isLetter || c.isNumber) ? c : "_")
        }
        return String(out.prefix(40))
    }

    /// PB-130 (Continue call): call_resumed once the recorder accepted the continue (its status resumed_n); none for a
    /// refused resume or a failed start. The end reason is a code, never a text.
    public static func callResumed(n: Int?, gapMin: Int, reason: String) -> [String: Any]? {
        guard let n = n, n > 0 else { return nil }
        return ["n": min(n, 100), "gap_min": min(max(gapMin, 0), 1440), "end_reason": ["meeting_end", "up_next", "orphan"].contains(reason) ? reason : "end_call"]
    }

    /// call_ended's properties. PB-177: `asks` is `CallAsks.count(tipsFile:)` of the call, the number call_quality has.
    public static func callEnded(minutes: Int, tips: Int, rated: Int, asks: Int, recorded: Bool, lines: Int? = nil,
                                 stopMs: Int? = nil, brief: String? = nil, resumed: Int = 0) -> [String: Any] {
        var p: [String: Any] = ["minutes": min(max(minutes, 0), 1440), "tips": tips, "rated": rated,
                                "asks": min(max(asks, 0), 100_000), "recorded": recorded]
        if let b = brief { p["brief"] = b }                                  // PB-89: none, chosen, auto, late
        if let l = lines { p["lines"] = min(max(l, 0), 100_000) }            // 0.24.1 (F7): 0 = nothing was recorded
        if let s = stopMs { p["stop_ms"] = min(max(s, 0), 3_600_000) }
        return callEndedResumed(p, resumed: resumed)                         // PB-130: parts 2 and later
    }

    /// PB-130: call_ended of part 2 and later carries the continue count (0 is not sent).
    public static func callEndedResumed(_ p: [String: Any], resumed: Int) -> [String: Any] {
        guard resumed > 0 else { return p }
        var q = p
        q["resumed"] = min(resumed, 100)
        return q
    }

    /// PB-465: the raw facts of one call's load, the same keys the Windows shell gives the core (call --ended > load):
    /// the recorder's numbers (status.json asr_rtf, queue_peak, load_mode, load_reason, asr_model), the call's polls
    /// (CallEnergy) and the Mac's memory. They stay on the Mac; only callLoad's buckets go.
    public static func callLoadFacts(minutes: Int, power: CallEnergy.Result?, asrRtf: Double?, queuePeak: Int?,
                                     loadMode: String?, loadReason: String?, asrModel: String?,
                                     memBytes: UInt64 = ProcessInfo.processInfo.physicalMemory) -> [String: Any] {
        var f: [String: Any] = ["minutes": minutes, "mem_bytes": memBytes]
        if let asrRtf { f["asr_rtf"] = asrRtf }
        if let queuePeak { f["queue_peak"] = queuePeak }
        if let loadMode { f["load_mode"] = loadMode; f["load_reason"] = loadReason ?? NSNull() }
        if let asrModel { f["asr_model"] = asrModel }
        if let r = power {
            if let s = r.batteryShare { f["battery_share"] = s }
            f["all_battery"] = r.allBattery
            if let mw = r.milliwatts { f["energy_mw"] = mw }
            if let m = r.memPressure { f["mem_pressure"] = m }
            if let s = r.swapPeakMB { f["swap_mb"] = s }
            if let a = r.batteryStart { f["batt_start"] = a }
            if let b = r.batteryEnd { f["batt_end"] = b }
        }
        return f
    }

    /// PB-465: the recorder's load_reason (nil = none) and asr_model (a repo id) from status.json, read in the call's
    /// poll for call_ended (only callLoad's fixed words for them go); `read` is false when the file cannot be read.
    public static func statusLoadWords(path: String) -> (read: Bool, reason: String?, model: String?) {
        guard let d = FileManager.default.contents(atPath: path),
              let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any] else { return (false, nil, nil) }
        return (true, o["load_reason"] as? String, o["asr_model"] as? String)
    }

    /// PB-465: transcriber.load_decision's reasons; call_ended's load_reason adds none and other.
    public static let loadReasons = ["manual", "benchmark", "battery", "thermal", "memory"]

    /// PB-465: call_ended's load buckets from the raw facts (rules/analytics.yaml, the same block as the server's).
    /// Mirror of livetips_m0.analytics.call_load_params; the vectors of spikes/m0/tests/fixtures/call_load_pb465.json
    /// run on both. What is not known is left out; never a number, a path or free text.
    public static func callLoad(_ f: [String: Any]) -> [String: String] {
        func num(_ k: String) -> Double? {
            guard let n = f[k] as? NSNumber, CFGetTypeID(n) != CFBooleanGetTypeID() else { return nil }
            let d = n.doubleValue
            return d.isFinite ? d : nil
        }
        var p: [String: String] = [:]
        if let r = num("asr_rtf"), r >= 0, let b = SpeechModel.rtfBucket(r) { p["asr_rtf"] = b }
        if let q = num("queue_peak"), q >= 0, let b = SpeechModel.queueBucket(Int(q)) { p["queue_peak"] = b }
        if let s = num("battery_share"), s >= 0, s <= 1 { p["on_battery"] = bucketPct(s * 100) }
        if let mw = num("energy_mw"), mw >= 0 { p["energy"] = mw < 300 ? "low" : mw <= 1000 ? "medium" : "high" }
        if let m = f["mem_pressure"] as? String, ["normal", "warn", "critical"].contains(m) { p["mem_pressure"] = m }
        if let mb = num("swap_mb"), mb >= 0 {
            p["swap_peak"] = mb <= 0 ? "0" : mb < 1024 ? "0-1" : mb < 4096 ? "1-4" : mb < 8192 ? "4-8" : "8+"
        }
        if let bytes = num("mem_bytes"), bytes > 0 {
            let gb = Int((bytes / 1_073_741_824).rounded(.down))
            p["mem_class"] = gb < 16 ? "8" : gb < 24 ? "16" : gb < 32 ? "24" : gb < 64 ? "32" : "64+"
        }
        if let m = f["load_mode"] as? String, ["full", "light"].contains(m) {
            p["load_mode"] = m
            let r = f["load_reason"] as? String
            p["load_reason"] = r == nil ? "none" : loadReasons.contains(r!) ? r! : "other"
        }
        if let name = SpeechModel.telemetryName(repo: f["asr_model"] as? String) { p["speech_model"] = name }
        if f["all_battery"] as? Bool == true, let mins = num("minutes"), mins >= 5, let a = num("batt_start"),
           let b = num("batt_end"), b >= 0, b <= a, a <= 100 {
            let h = (a - b) / (mins / 60)
            p["battery_per_hour"] = h <= 0 ? "0" : h < 10 ? "0-10" : h < 25 ? "10-25" : h < 50 ? "25-50" : "50+"
        }
        return p
    }

    /// PB-465: call_ended with the load buckets of `facts` (callLoadFacts) added.
    public static func callEndedLoad(_ p: [String: Any], _ facts: [String: Any]?) -> [String: Any] {
        guard let facts else { return p }
        var q = p
        for (k, v) in callLoad(facts) { q[k] = v }
        return q
    }

    /// The uid by which a line of the tips file counts as a shown card for tip_shown and first_tip, or nil: a finished
    /// row with a uid. PB-119 review r8: HELP NOW rows (answer card and its update, uid "sos...") are left out, as on
    /// main, where HELP NOW rows had no uid.
    public static func shownTipUid(_ d: [String: Any]) -> String? {
        guard d["partial"] as? Bool != true, let uid = d["uid"] as? String, !uid.isEmpty, !uid.hasPrefix("sos") else { return nil }
        return uid
    }

    /// The call type of rules/meeting.yaml (auto, presentation, interview, coach, transcript) as v2 names it.
    public static func callType(_ raw: String?) -> String {
        let v = (raw ?? "auto").lowercased()
        switch v {
        case "auto", "", "general": return "general"
        case "presentation", "interview", "transcript", "sales", "standup", "rehearsal": return v
        default: return "other"
        }
    }

    /// An AI way of Settings > AI (prep, tips, after, sheet routes and the names PrepRunner logs) as a `provider`.
    public static func provider(route: String?) -> String {
        switch (route ?? "").lowercased() {
        case "code", "plan", "claude": return "claude"
        case "api", "claude_api": return "claude_api"
        case "codex", "chatgpt": return "codex"
        case "openai", "openai_api": return "openai_api"
        case "gemini": return "gemini"
        case "local", "ollama": return "local"
        default: return "none"
        }
    }

    /// settings_snapshot goes once a day, at the first launch of the local day.
    public static func snapshotDue(last: Date?, now: Date, calendar: Calendar = .current) -> Bool {
        guard let last else { return true }
        return !calendar.isDate(last, inSameDayAs: now) && now > last
    }

    /// What the last run left behind, read at launch: an update (`app_update {from, to}`) and whether it ended without
    /// a quit (`crash_prev_session`). `lastVersion` and `cleanQuit` are what the previous run stored.
    public struct LaunchFacts: Equatable {
        public var updatedFrom: String?
        public var crashed: Bool
        public init(updatedFrom: String?, crashed: Bool) { self.updatedFrom = updatedFrom; self.crashed = crashed }
    }
    public static func launchFacts(lastVersion: String?, cleanQuit: Bool?, current: String) -> LaunchFacts {
        let from = lastVersion.flatMap { $0 != current && versionOr($0, nil) != nil && versionOr(current, nil) != nil ? $0 : nil }
        return LaunchFacts(updatedFrom: from, crashed: cleanQuit == false)
    }

    /// One error, its area and code from the fixed lists (spec 6.6); the message itself never goes.
    public static func errorCode(status: Int? = nil, _ e: Error? = nil) -> String {
        if let s = status {
            switch s {
            case 401, 403: return "auth_expired"
            case 404: return "not_found"
            case 409: return "conflict"
            case 413: return "too_large"
            case 429: return "rate_limit"
            case 400..<500: return "server_4xx"
            case 500..<600: return "server_5xx"
            case 0: return "network"
            default: break
            }
        }
        if let u = e as? URLError {
            switch u.code {
            case .timedOut: return "timeout"
            case .notConnectedToInternet, .networkConnectionLost, .dataNotAllowed: return "offline"
            case .cancelled: return "cancelled"
            default: return "network"
            }
        }
        if e is CancellationError { return "cancelled" }
        if let n = e as NSError?, n.domain == NSCocoaErrorDomain {
            if [NSFileWriteOutOfSpaceError].contains(n.code) { return "disk_full" }
            if [NSFileReadNoPermissionError, NSFileWriteNoPermissionError].contains(n.code) { return "permission" }
            if [NSFileNoSuchFileError, NSFileReadNoSuchFileError].contains(n.code) { return "not_found" }
            if n.code >= 3840 && n.code <= 3851 { return "parse" }
        }
        return "other"
    }

    /// S5 (17.11): a code from the fixed list for an error that only comes as a message (a recorder, a sidecar, a CLI).
    /// The message is read here and never sent.
    public static func errorCode(message: String) -> String {
        let m = message.lowercased()
        func has(_ w: String...) -> Bool { w.contains { m.contains($0) } }
        // 0.24.1 (F7): what the first outside user's logs had to be read for, before the generic words below
        if has("no module named", "modulenotfounderror", "importerror", "cannot import name") { return "module_missing" }
        if has("model is not installed", "model not found", "no whisper model", "model is missing") { return "model_missing" }
        if has("is not installed", "not installed yet", "command not found") { return "not_installed" }
        if has("no database", "no destination", "no meetings database", "notion is off", "no notion token") { return "no_destination" }
        if has("python 3.15", "requires-python", "no matching distribution", "python is too new", "unsupported python") { return "python_unsupported" }
        if has("timed out", "timeout") { return "timeout" }
        if has("rate limit", "rate_limit", "429", "too many requests") { return "rate_limit" }
        if has("quota", "usage limit", "credit") { return "quota" }
        if has("api key", "invalid key", "invalid_api_key", "invalid x-api-key") { return "key_invalid" }
        if has("401", "unauthorized", "unauthenticated", "token expired", "expired token", "sign in again") { return "auth_expired" }
        if has("permission", "not permitted", "not authorized", "denied", "tcc") { return "permission" }
        if has("no space", "disk full", "out of space") { return "disk_full" }
        if has("offline", "not connected to the internet", "network connection was lost") { return "offline" }
        if has("could not connect", "connection refused", "network") { return "network" }
        if has("not found", "no such file", "404") { return "not_found" }
        if has("cancelled", "canceled") { return "cancelled" }
        if has("unsupported", "not supported") { return "unsupported" }
        if has("too large", "too long", "413") { return "too_large" }
        if has("crash", "exited with", "signal") { return "crashed" }
        if has("500", "502", "503", "504", "overloaded", "internal server error") { return "server_5xx" }
        return "other"
    }
}
