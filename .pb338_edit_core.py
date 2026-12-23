p = 'app/Sources/LiveTipsCore/Analytics.swift'
s = open(p, encoding='utf-8', newline='').read()
nl = '\r\n' if '\r\n' in s else '\n'
s = s.replace('\r\n', '\n')

def rep(old, new):
    global s
    assert old in s, old[:60]
    s = s.replace(old, new)

old = '''    public static func backoff(failures: Int) -> TimeInterval { min(3600, 60 * pow(2, Double(max(0, failures - 1)))) }
'''
new = old + '''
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
        var l = "telemetry queue: waiting events=\\(events) batches=\\(batches)"
        if let h = holdUntil, h > now { l += " hold_s=\\(Int(h.timeIntervalSince(now).rounded(.up)))" }
        return l
    }
'''
rep(old, new)

rep('''        public func append(_ e: Event, signedIn: Bool) {
            try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
            var line = e.json; line["_auth"] = signedIn
''', '''        public func append(_ e: Event, signedIn: Bool, owner: String? = nil) {
            try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
            var line = e.json; line["_auth"] = signedIn
            if signedIn, let owner, !owner.isEmpty { line["_own"] = owner }       // PB-338: the account that made it
''')

rep('''            var signed: [[String: Any]] = [], anon: [[String: Any]] = []
            for ln in t.split(separator: "\\n") {
                guard var o = (try? JSONSerialization.jsonObject(with: Data(ln.utf8))) as? [String: Any] else { continue }
                let auth = (o.removeValue(forKey: "_auth") as? Bool) == true
                if auth { signed.append(o) } else { o.removeValue(forKey: "o"); anon.append(o) }
            }
            var n = 0
            let stamp = String(format: "%013.0f", now.timeIntervalSince1970 * 1000)
            for (route, evs) in [("events", signed), ("batch", anon)] {
                for c in chunks(evs) {
                    let id = UUID().uuidString.lowercased()
                    let file: [String: Any] = ["route": route, "body": body(h, batch: id, events: c, sentAt: now)]
''', '''            var signed: [String: [[String: Any]]] = [:], anon: [[String: Any]] = []     // signed: by owner ("" = untagged)
            var order: [String] = []
            for ln in t.split(separator: "\\n") {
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
''')

rep('''        public func read(_ u: URL) -> (route: String, body: [String: Any])? {
            guard let d = try? Data(contentsOf: u), let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any],
                  let r = o["route"] as? String, let b = o["body"] as? [String: Any] else { return nil }
            return (r, b)
        }
''', '''        public func read(_ u: URL) -> (route: String, body: [String: Any], owner: String)? {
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
''')

rep('''        @discardableResult
        public func filter(_ keep: (_ route: String, _ event: [String: Any]) -> Bool) -> Int {
            var dropped = 0
            for u in batches {
                guard let d = try? Data(contentsOf: u), var f = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any],
                      let r = f["route"] as? String, var b = f["body"] as? [String: Any] else { remove(u); continue }
                let evs = (b["events"] as? [[String: Any]]) ?? []
                let kept = evs.filter { keep(r, $0) }
''', '''        @discardableResult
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
''')

open(p, 'w', encoding='utf-8', newline='').write(s.replace('\n', nl))
print('ok')
