import Foundation

/// PB-363 (PB-29 P3, spec 4.4 steps 3 to 5 and 8, 4.9): the Mac prepares a call that was asked for on the phone.
/// The client of the server's prep-request routes lives in this one small file, so a shape difference with the server
/// card (PB-362, built in parallel) is a one-file fix. Pure and injectable: the network, the preparation and the clock
/// come in as closures, CoreChecks `phonePrepPB363` drives them with fakes.
///
/// What the Mac does: while it runs and is signed in it asks `GET /v1/prep-requests?pending` (every `PN_PWA_MAC_POLL_S`
/// seconds, default 10, the server's own `poll_s` wins; on wake too), never during a live call. For each request it
/// claims with its device id (a lost claim is dropped quietly), prepares unattended, and sends `complete` (`ran_on`
/// `mac`, `local_only` when nothing was uploaded) or `failed` with a code from a closed set and nothing else. No text of
/// the call or the sheet is in any of these requests (the sheet goes through the existing phone calendar upload).
///
/// Perf note (the poll): one small GET with an empty-list answer, every 10 s at most, outside a call; no file read, no
/// main-thread work beyond the timer and the request. When the server says the feature is off, or answers 404 or 503
/// (an older server), the Mac asks once every 10 minutes. The failure of a poll backs off (doubling to 5 minutes).
public enum PhonePrep {

    /// The server contract (server `pwa_prep.py`, PB-362 and PB-364; matched in PB-365 fix 1).
    ///   GET  /v1/prep-requests?pending   -> {"enabled": true, "poll_s": 10, "items": [{"id": "...", "event_key": "...", "call_id": null,
    ///                                        "kind": "sheet", "state": "pending", "claimed_by": null, ...}]}
    ///   POST /v1/prep-requests/{id}/claim    {"device": "<the Mac's device id>"}  -> 2xx: yours; 409, 404, 410, 403: not yours (quiet)
    ///   POST /v1/prep-requests/{id}/complete {"ran_on": "mac", "local_only": false}
    ///   POST /v1/prep-requests/{id}/failed   {"reason": "needs_setup" | "no_credit" | "busy" | "not_signed_in" | "error"}
    /// The server refuses unknown fields (strict bodies), so each body carries exactly these.
    /// PB-365 (P4), the shape proposed for the server's side, NOT served by the server yet (a server follow-up card): the same
    /// pending answer adds `"server_preps": [{"event_key": "<64 hex>" | "call_id": "<uuid>", "made_at": "<ISO time>"}]`, the
    /// newest unexpired revision of each event or call, ids and a time only, empty while the P4 switch
    /// `PN_PWA_SERVER_PREP_ENABLED` is off; optionally `"server_prep_enabled": false` too (the Mac then ignores any list).
    /// Until the server sends it no notice shows.
    /// A request the person chose the server for is `running_server` and not in `items`; the Mac skips that state anyway.
    public enum Contract {
        public static let pendingPath = "/v1/prep-requests?pending"
        public static func claimPath(_ id: String) -> String { "/v1/prep-requests/" + id + "/claim" }
        public static func completePath(_ id: String) -> String { "/v1/prep-requests/" + id + "/complete" }
        public static func failedPath(_ id: String) -> String { "/v1/prep-requests/" + id + "/failed" }
    }

    // MARK: what the server says

    public struct Request: Equatable {
        public var id: String
        public var eventKey: String
        /// PB-365 (spec 4.4 step 6): the person chose the server for this request (its state is `running_server`). The Mac
        /// does not claim it, ever: one request never runs on both (the server also refuses that claim).
        public var chosenServer: Bool
        public init(id: String, eventKey: String, chosenServer: Bool = false) {
            self.id = id; self.eventKey = eventKey; self.chosenServer = chosenServer
        }
    }

    // MARK: a preparation the server made (PB-365, PB-29 P4)

    /// The server's own preparation of an event or a call, as the pending answer lists it (`server_preps`: `event_key`
    /// and or `call_id`, `made_at`). The Mac only shows it ("A preparation from the phone exists", Open). It holds ids
    /// and a time and nothing of a sheet: nothing here can become the Mac's sheet, `prepBase` or the upload record.
    public struct ServerPrep: Equatable {
        public var eventKey: String?
        public var callID: String?
        public var madeAt: Date?
        public init(eventKey: String?, callID: String?, madeAt: Date?) { self.eventKey = eventKey; self.callID = callID; self.madeAt = madeAt }
    }

    /// The notices of a poll answer. Nothing for a status that is not 2xx (an older server, no network), for the phone
    /// preparation off, for the server preparation switch (P4) said off in the same answer, for a broken answer, and for an
    /// entry with no well-formed id (an event key is 64 hex, a call id a UUID, as the phone app's pages accept them).
    public static func parseServerPreps(status: Int?, body: Data) -> [ServerPrep] {
        guard let status, (200..<300).contains(status),
              let o = (try? JSONSerialization.jsonObject(with: body)) as? [String: Any], (o["enabled"] as? Bool) != false,
              (o["server_prep_enabled"] as? Bool) != false else { return [] }
        var out: [ServerPrep] = []
        for r in (o["server_preps"] as? [[String: Any]]) ?? [] {
            let key = (r["event_key"] as? String).flatMap { isEventKey($0) ? $0 : nil }
            let call = (r["call_id"] as? String).flatMap { UUID(uuidString: $0) != nil ? $0.lowercased() : nil }
            guard key != nil || call != nil else { continue }
            out.append(ServerPrep(eventKey: key, callID: call, madeAt: parseTime(r["made_at"] as? String)))
        }
        return out
    }

    /// The phone calendar's event key: 64 lowercase hex (PB-384, the server's `EVENT_KEY`).
    public static func isEventKey(_ s: String) -> Bool {
        s.utf8.count == 64 && s.utf8.allSatisfy { (48...57).contains($0) || (97...102).contains($0) }
    }

    /// When a Mac sheet (`.sheet.json`) was last built or refreshed, as `noticeShows` compares it; nil when unreadable.
    public static func sheetTime(json: Data) -> Date? {
        guard let o = (try? JSONSerialization.jsonObject(with: json)) as? [String: Any] else { return nil }
        return parseTime(o["refreshed_at"] as? String) ?? parseTime(o["built_at"] as? String)
    }

    /// A time as the server writes it (`2026-12-24T10:00:00Z`, microseconds, `+00:00`) or as the Mac's sheet keeps it
    /// (`built_at`, `refreshed_at`, also a bare date). The fraction is dropped (seconds are enough to compare); nil when it
    /// is none of these. One parser for both sides of `noticeShows`, so a format difference cannot keep the line on.
    public static func parseTime(_ s: String?) -> Date? {
        guard var t = s?.trimmingCharacters(in: .whitespaces), !t.isEmpty else { return nil }
        if let r = t.range(of: #"\.\d+"#, options: .regularExpression) { t.removeSubrange(r) }
        if let d = ISO8601DateFormatter().date(from: t) { return d }
        if t.count == 10 {
            let f = ISO8601DateFormatter(); f.formatOptions = [.withFullDate]
            return f.date(from: t)
        }
        return nil
    }

    /// 4.4 step 8: the notice shows until the Mac has a preparation of its own made at or after the server's one (the
    /// Mac's result then wins on every device and the server's stays in history, on the server). Without a time of the
    /// server's preparation, the Mac's own preparation wins (the line would otherwise never go away); with no own one, show.
    public static func noticeShows(_ p: ServerPrep, ownPreparedAt: Date?) -> Bool {
        guard let own = ownPreparedAt else { return true }
        guard let made = p.madeAt else { return false }
        return own < made
    }

    /// What Open opens: the phone app's page of that event or call, served by the Pacenote server at `/m/` (spec 4.1), in
    /// the person's browser. The phone app routes by the hash only (`#/event/<key>`, `#/call/<id>`) and drops a query, so
    /// the ids go in the fragment; a call's id before an event's key, each checked again. The address is a link to read,
    /// not a write: opening it changes nothing on the Mac.
    public static func openURL(base: URL, _ p: ServerPrep) -> URL? {
        guard var c = URLComponents(url: base, resolvingAgainstBaseURL: false), c.scheme == "https" || c.scheme == "http" else { return nil }
        c.path = (c.path.hasSuffix("/") ? String(c.path.dropLast()) : c.path) + "/m/"
        c.query = nil
        if let call = p.callID, UUID(uuidString: call) != nil { c.fragment = "/call/" + call.lowercased() }
        else if let key = p.eventKey, isEventKey(key) { c.fragment = "/event/" + key }
        else { return nil }
        return c.url
    }

    /// The notice for an event (by its key) or a call (by its id), nil when none or when the Mac's later preparation wins.
    public static func notice(eventKey: String?, callID: String?, in list: [ServerPrep], ownPreparedAt: Date?) -> ServerPrep? {
        list.first { p in
            ((eventKey != nil && p.eventKey == eventKey) || (callID != nil && p.callID == callID)) && noticeShows(p, ownPreparedAt: ownPreparedAt)
        }
    }

    public enum Answer: Equatable {
        case requests([Request], pollS: Int?)
        case off          // the server says preparation from the phone is off
        case notThere     // 404, 405, 501, 503: an older server or a server without the route
        case trouble      // no network, 401, 5xx, a broken answer: tried again with a back-off
    }

    public static func parse(status: Int?, body: Data) -> Answer {
        guard let status else { return .trouble }
        if [404, 405, 501, 503].contains(status) { return .notThere }
        guard (200..<300).contains(status) else { return .trouble }
        guard let o = (try? JSONSerialization.jsonObject(with: body)) as? [String: Any] else { return .trouble }
        if (o["enabled"] as? Bool) == false { return .off }
        var out: [Request] = []
        var seen = Set<String>()
        for r in (o["items"] as? [[String: Any]]) ?? [] {
            guard let id = r["id"] as? String, !id.isEmpty, id.count <= 80, !id.contains("/"), !id.contains("?"),
                  let key = r["event_key"] as? String, !key.isEmpty else { continue }
            if let kind = r["kind"] as? String, kind != "sheet" { continue }       // only the Meeting Sheet is asked for in P3
            let chosen = (r["state"] as? String) == "running_server"               // the person chose the server (P4)
            if seen.insert(id).inserted { out.append(Request(id: id, eventKey: key, chosenServer: chosen)) }
        }
        return .requests(out, pollS: (o["poll_s"] as? Int) ?? (o["poll_s"] as? Double).map { Int($0) })
    }

    // MARK: failure codes (closed set, no text)

    public enum Failure: String, CaseIterable, Equatable {
        case needsSetup = "needs_setup"      // the preparation asks a choice only the person can make (no route, no Claude Code, no project card)
        case noCredit = "no_credit"          // the chosen AI is out and no other can run
        case busy                            // a preparation or a live call is running
        case notSignedIn = "not_signed_in"   // the Pacenote account is signed out
        case error
    }

    /// Why a preparation that could not run or did not finish, as a code: the AI is out (credit, quota, limit) first,
    /// then a missing route, key or Claude Code, else a plain error. Never from the text of an error line.
    public static func failure(creditOut: Bool, setupMissing: Bool) -> Failure {
        creditOut ? .noCredit : setupMissing ? .needsSetup : .error
    }

    // MARK: the bodies (the only fields that leave the Mac)

    public static func claimBody(deviceID: String) -> Data { json(["device": deviceID]) }
    public static func completeBody(localOnly: Bool) -> Data { json(["ran_on": "mac", "local_only": localOnly]) }
    public static func failedBody(_ f: Failure) -> Data { json(["reason": f.rawValue]) }

    private static func json(_ o: [String: Any]) -> Data { (try? JSONSerialization.data(withJSONObject: o, options: [.sortedKeys])) ?? Data() }

    /// 4.4 step 5, 4.9: nothing was uploaded when the event has no project, its project does not sync (or is private by
    /// default, or has no server id), or the sheet upload is off (the Show on my phone switch). A project kept on the
    /// server (M2, M3) uploads no sheet from here by design (the phone reads its objects), which is not local only.
    public static func localOnly(projectGoes: Bool, hasProjectID: Bool, phoneSwitchOn: Bool, mode: StorageMode) -> Bool {
        guard projectGoes, hasProjectID else { return true }
        if mode.onServer { return false }
        return !phoneSwitchOn
    }

    // MARK: when to ask

    public enum Cadence {
        public static let defaultPollS = 10
        public static let minPollS = 5
        public static let maxPollS = 300
        /// Feature off, or an older server: one question in 10 minutes.
        public static let slowS = 600
        public static let envName = "PN_PWA_MAC_POLL_S"

        /// The interval between polls: the server's `poll_s` wins, then the environment, then 10 s; kept inside 5 to 300 s.
        public static func pollS(server: Int?, env: String?) -> Int {
            let v = server ?? env.flatMap { Int($0.trimmingCharacters(in: .whitespaces)) } ?? defaultPollS
            return min(maxPollS, max(minPollS, v))
        }

        /// After a failed poll: the interval doubles per failure, up to 5 minutes.
        public static func backoff(pollS: Int, failures: Int) -> Int {
            var s = pollS
            for _ in 0..<max(0, min(failures, 6)) { s = min(maxPollS, s * 2) }
            return s
        }
    }

    /// Never during a live call (the live path stays untouched; the poll resumes after), never signed out, never without
    /// a device id to claim with, never twice at once.
    public static func mayPoll(callOn: Bool, signedIn: Bool, deviceID: String?, polling: Bool) -> Bool {
        !callOn && signedIn && !(deviceID ?? "").isEmpty && !polling
    }

    // MARK: one poll

    public struct State: Equatable {
        public var seen: Set<String> = []       // request ids this run has claimed or lost: never claimed again
        public var failures = 0
        public var pollS = Cadence.defaultPollS
        public var delay: Int = Cadence.defaultPollS    // seconds until the next poll
        public var serverPreps: [ServerPrep] = []       // PB-365: what the server prepared, from the last good poll
        public init(pollS: Int = Cadence.defaultPollS) { self.pollS = pollS; self.delay = pollS }
    }

    public struct Env {
        public var callOn: Bool
        public var signedIn: Bool
        public var deviceID: String?
        public var envPoll: String?
        public init(callOn: Bool, signedIn: Bool, deviceID: String?, envPoll: String? = nil) {
            self.callOn = callOn; self.signedIn = signedIn; self.deviceID = deviceID; self.envPoll = envPoll
        }
    }

    public enum Prepared: Equatable {
        case done(localOnly: Bool)
        case failed(Failure)
    }

    public typealias Send = (_ method: String, _ path: String, _ body: Data?) async -> (status: Int, body: Data)?

    /// One pass: ask, then for each request in order claim, prepare, report. A lost claim is dropped quietly. A claim the
    /// network lost is tried again at the next poll. Requests are served one after the other (one preparation at a time).
    /// Without a live call to wait for, `prepare` answers `busy` itself when a preparation of another call is running.
    public static func tick(_ env: Env, state: State, send: Send, prepare: (Request) async -> Prepared,
                            log: (String) -> Void = { _ in }) async -> State {
        var s = state
        guard mayPoll(callOn: env.callOn, signedIn: env.signedIn, deviceID: env.deviceID, polling: false) else { return s }
        let r = await send("GET", Contract.pendingPath, nil)
        switch parse(status: r?.status, body: r?.body ?? Data()) {
        case .off, .notThere:
            s.failures = 0; s.delay = Cadence.slowS
            s.serverPreps = []              // an older server or the feature off: no notice
            if let r, ![200].contains(r.status) { log("poll \(r.status)") }
            return s
        case .trouble:
            s.failures += 1
            s.delay = Cadence.backoff(pollS: s.pollS, failures: s.failures)
            log("poll " + (r.map { String($0.status) } ?? "no network"))
            return s
        case .requests(let list, let server):
            s.failures = 0
            s.pollS = Cadence.pollS(server: server, env: env.envPoll)
            s.delay = s.pollS
            s.serverPreps = parseServerPreps(status: r?.status, body: r?.body ?? Data())
            // PB-365: a request the person chose the server for is never claimed (nor marked seen: nothing was asked of it)
            for req in list where !s.seen.contains(req.id) && !req.chosenServer {
                let c = await send("POST", Contract.claimPath(req.id), claimBody(deviceID: env.deviceID ?? ""))
                switch claim(status: c?.status) {
                case .unreachable: return s              // the same request is offered again at the next poll
                case .lost: s.seen.insert(req.id); continue
                case .won: s.seen.insert(req.id)
                }
                switch await prepare(req) {
                case .done(let local):
                    await report(send, Contract.completePath(req.id), completeBody(localOnly: local), "complete", log)
                case .failed(let f):
                    await report(send, Contract.failedPath(req.id), failedBody(f), "failed", log)
                }
            }
            return s
        }
    }

    /// complete or failed: no answer or a 5xx is sent once more (the request is already this Mac's, a lost answer would
    /// leave it claimed until it expires); every unanswered or refused report is logged with its status only.
    static func report(_ send: Send, _ path: String, _ body: Data, _ what: String, _ log: (String) -> Void) async {
        for _ in 0..<2 {
            let x = await send("POST", path, body)
            if let x, (200..<300).contains(x.status) { return }
            log(what + " " + (x.map { String($0.status) } ?? "no network"))
            if let x, x.status < 500 { return }          // a 4xx is the server's answer: sending again changes nothing
        }
    }

    public enum Claim: Equatable { case won, lost, unreachable }

    /// 2xx: this Mac won. 4xx (taken, gone, expired, not this account's): lost, no report. No answer, 5xx, 401, 408, 429:
    /// not decided, the request is claimed again at the next poll.
    public static func claim(status: Int?) -> Claim {
        guard let s = status else { return .unreachable }
        if (200..<300).contains(s) { return .won }
        if (400..<500).contains(s), ![401, 408, 429].contains(s) { return .lost }
        return .unreachable
    }

    // MARK: waiting for the preparation

    public enum Observed: Equatable { case running, queued, ready, failed, stopped, idle }
    public enum Verdict: Equatable { case done, failed, stopped }

    /// How this call's preparation ended, as Up next was told (`UpNext.prepFinished`), recorded after this run was asked
    /// for. Only this record says ready: an older `prepBase` of the event, or another call's run, never does.
    public enum Finish: Equatable { case ok, failed, stopped }

    /// The numbered record of how each call's latest preparation ended (Up next keeps one, in memory). A phone request
    /// takes the `mark` before it starts the run and reads only an end noted after it, for its own call id.
    public struct Finishes {
        public private(set) var mark = 0
        private var last: [UUID: (seq: Int, finish: Finish)] = [:]
        public init() {}
        public mutating func note(_ id: UUID, ok: Bool, stopped: Bool) {
            mark += 1
            let f: Finish = ok ? .ok : stopped ? .stopped : .failed
            last[id] = (seq: mark, finish: f)
        }
        public func finish(of id: UUID, after mark: Int) -> Finish? {
            guard let e = last[id], e.seq > mark else { return nil }
            return e.finish
        }
    }

    /// The answer for a settled wait: nil is done (complete, after the upload check). A Stop, a run that ended with no
    /// record and a wait that gave up are `error`; a failure is credit, then setup, then error.
    public static func code(_ v: Verdict, creditOut: Bool, setupMissing: Bool) -> Failure? {
        switch v {
        case .done: return nil
        case .stopped: return .error
        case .failed: return failure(creditOut: creditOut, setupMissing: setupMissing)
        }
    }

    /// What the Mac sees of this request's preparation. `mineRunning` is the runner working for this call id (not any
    /// call), `queued` is this call waiting in line, `finish` is the end recorded since this run was asked for (nil:
    /// none yet). An end wins over everything else: another preparation may already run right after this one.
    public static func observe(finish: Finish?, mineRunning: Bool, queued: Bool) -> Observed {
        switch finish {
        case .ok: return .ready
        case .failed: return .failed
        case .stopped: return .stopped
        case nil: return mineRunning ? .running : queued ? .queued : .idle
        }
    }

    /// How long a started preparation may show nothing before it counts as stopped (the Google links step and the
    /// server step run before the runner shows itself, a route switch has a short gap), and how long it may run at all.
    public static let idleGraceS: TimeInterval = 30
    public static let giveUpS: TimeInterval = 45 * 60

    /// nil: keep waiting. `idleFor` counts from the last time this run was seen running or queued (from the start when
    /// it never was), `started` from the start. `stopped` is a Stop, a run that ended with no record or a wait that gave
    /// up (all answered `error`).
    public static func settled(_ o: Observed, idleFor: TimeInterval, started: TimeInterval) -> Verdict? {
        if started >= giveUpS { return .stopped }
        switch o {
        case .ready: return .done
        case .failed: return .failed
        case .stopped: return .stopped
        case .running, .queued: return nil
        case .idle: return idleFor >= idleGraceS ? .stopped : nil
        }
    }
}
