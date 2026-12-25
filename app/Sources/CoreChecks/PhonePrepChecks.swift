import Foundation
import LiveTipsCore

/// PB-363 (PB-29 P3): the Mac prepares a call asked for on the phone. Poll and claim, every failure code, local_only,
/// no poll during a call, two requests in a row, an older server, a lost claim, the bodies, the cadence (the perf note).
func phonePrepPB363() {
    typealias P = PhonePrep
    let uid = "11111111-1111-1111-1111-111111111111", dev = "22222222-2222-2222-2222-222222222222"

    final class Got { var ids: [String] = []; var logs: [String] = [] }

    // an item as the server's `view(row, mac=True)` writes it (pwa_prep.py), not a shape of our own
    func item(_ id: String, _ key: String) -> [String: Any] {
        ["id": id, "event_key": key, "call_id": NSNull(), "kind": "sheet", "state": "pending", "reason": NSNull(), "ran_on": NSNull(),
         "local_only": false, "claim_deadline": "2026-12-24T10:00:30+00:00", "created_at": "2026-12-24T10:00:00+00:00",
         "updated_at": "2026-12-24T10:00:00+00:00", "completed_at": NSNull(), "claimed_by": NSNull()]
    }
    func pending(_ ids: [(String, String)], poll: Int? = nil, enabled: Bool? = nil) -> Data {
        var o: [String: Any] = ["items": ids.map { item($0.0, $0.1) }]
        if let poll { o["poll_s"] = poll }
        if let enabled { o["enabled"] = enabled }
        return (try? JSONSerialization.data(withJSONObject: o)) ?? Data()
    }

    // a fake server and a fake Mac
    final class Fake {
        var log: [(method: String, path: String, body: String)] = []
        var pendingStatus: Int? = 200
        var pendingBody = Data()
        var claimStatus: [String: Int] = [:]          // per request id; default 200
        var reportStatus: [Int?] = []                 // the answers to complete and failed, in order; then 200
        var sent: [String] { log.map { $0.method + " " + $0.path } }
        func send(_ m: String, _ p: String, _ b: Data?) -> (status: Int, body: Data)? {
            log.append((m, p, String(data: b ?? Data(), encoding: .utf8) ?? ""))
            if p == P.Contract.pendingPath { return pendingStatus.map { ($0, pendingBody) } }
            if p.hasSuffix("/claim") {
                let id = p.replacingOccurrences(of: "/v1/prep-requests/", with: "").replacingOccurrences(of: "/claim", with: "")
                return (claimStatus[id] ?? 200, Data())
            }
            if !reportStatus.isEmpty { return reportStatus.removeFirst().map { ($0, Data()) } }
            return (200, Data())
        }
    }
    func tick(_ f: Fake, env: P.Env, state: P.State = P.State(), prepare: @escaping (P.Request) -> P.Prepared = { _ in .done(localOnly: false) },
              got: Got? = nil) -> P.State {
        var out = state
        let sem = DispatchSemaphore(value: 0)
        Task {
            out = await P.tick(env, state: state, send: { m, p, b in f.send(m, p, b) }, prepare: { r in
                got?.ids.append(r.id)
                return prepare(r)
            }, log: { got?.logs.append($0) })
            sem.signal()
        }
        sem.wait()
        return out
    }
    let on = P.Env(callOn: false, signedIn: true, deviceID: dev)

    // 1. the contract's paths
    expect(P.Contract.pendingPath == "/v1/prep-requests?pending", "PB-363: the poll path")
    expect(P.Contract.claimPath("r1") == "/v1/prep-requests/r1/claim" && P.Contract.completePath("r1") == "/v1/prep-requests/r1/complete"
           && P.Contract.failedPath("r1") == "/v1/prep-requests/r1/failed", "PB-363: claim, complete and failed paths")

    // 2. poll and claim: the claim carries the device id; complete says ran_on mac and local_only
    do {
        let f = Fake(); f.pendingBody = pending([("r1", "k1")], poll: 15)
        let got = Got()
        let st = tick(f, env: on, got: got)
        expect(f.sent == ["GET /v1/prep-requests?pending", "POST /v1/prep-requests/r1/claim", "POST /v1/prep-requests/r1/complete"], "PB-363: poll, claim, prepare, complete: \(f.sent)")
        expect(f.log[1].body == "{\"device\":\"\(dev)\"}", "PB-363: the claim carries the device id as the server names it (`device` only)")
        expect(f.log[2].body == "{\"local_only\":false,\"ran_on\":\"mac\"}", "PB-363: complete says ran_on mac: \(f.log[2].body)")
        expect(got.ids == ["r1"], "PB-363: the Mac prepared the request once")
        expect(st.pollS == 15 && st.delay == 15, "PB-363: the poll interval is taken from the server's answer")
    }

    // 3. the interval: the server's wins, then PN_PWA_MAC_POLL_S, then 10 s; always 5 to 300 s
    expect(P.Cadence.pollS(server: nil, env: nil) == 10, "PB-363: default 10 s")
    expect(P.Cadence.pollS(server: nil, env: "20") == 20, "PB-363: the environment sets it")
    expect(P.Cadence.pollS(server: 30, env: "20") == 30, "PB-363: the server's answer wins")
    expect(P.Cadence.pollS(server: 0, env: nil) == 5 && P.Cadence.pollS(server: 1, env: "x") == 5, "PB-363: never faster than 5 s")
    expect(P.Cadence.pollS(server: 99999, env: nil) == 300 && P.Cadence.pollS(server: nil, env: "junk") == 10, "PB-363: never slower than 5 min; junk is the default")
    expect(P.Cadence.backoff(pollS: 10, failures: 0) == 10 && P.Cadence.backoff(pollS: 10, failures: 2) == 40
           && P.Cadence.backoff(pollS: 10, failures: 50) == 300, "PB-363: a failed poll doubles the wait, up to 5 minutes")

    // 4. never during a live call; the poll resumes after
    do {
        let f = Fake(); f.pendingBody = pending([("r1", "k1")])
        _ = tick(f, env: P.Env(callOn: true, signedIn: true, deviceID: dev))
        expect(f.log.isEmpty, "PB-363: a live call: no poll at all, no claim")
        _ = tick(f, env: on)
        expect(f.sent.first == "GET /v1/prep-requests?pending", "PB-363: the poll resumes after the call")
    }
    expect(P.mayPoll(callOn: false, signedIn: true, deviceID: dev, polling: false), "PB-363: signed in, no call: poll")
    expect(!P.mayPoll(callOn: false, signedIn: false, deviceID: dev, polling: false), "PB-363: signed out: no poll")
    expect(!P.mayPoll(callOn: false, signedIn: true, deviceID: nil, polling: false) && !P.mayPoll(callOn: false, signedIn: true, deviceID: "", polling: false),
           "PB-363: no device id to claim with: no poll")
    expect(!P.mayPoll(callOn: false, signedIn: true, deviceID: dev, polling: true), "PB-363: one poll at a time")
    do {
        let f = Fake()
        _ = tick(f, env: P.Env(callOn: false, signedIn: false, deviceID: dev))
        expect(f.log.isEmpty, "PB-363: signed out: not a request")
    }

    // 5. a lost claim is dropped quietly (no failed, no prepare), and not tried again
    do {
        let f = Fake(); f.pendingBody = pending([("r1", "k1")]); f.claimStatus["r1"] = 409
        let got = Got()
        var st = tick(f, env: on, got: got)
        expect(f.sent == ["GET /v1/prep-requests?pending", "POST /v1/prep-requests/r1/claim"] && got.ids.isEmpty, "PB-363: a lost claim: nothing else is sent, nothing prepared: \(f.sent)")
        f.log = []
        st = tick(f, env: on, state: st, got: got)
        expect(f.sent == ["GET /v1/prep-requests?pending"], "PB-363: a request already lost is not claimed again")
        for code in [404, 410, 403] { expect(P.claim(status: code) == .lost, "PB-363: claim \(code) is lost, quietly") }
        for code in [401, 408, 429, 500, 503] { expect(P.claim(status: code) == .unreachable, "PB-363: claim \(code) is not decided") }
        expect(P.claim(status: nil) == .unreachable && P.claim(status: 200) == .won && P.claim(status: 204) == .won, "PB-363: 2xx is a win, no answer is not decided")
    }

    // 6. a claim the network lost is tried again at the next poll
    do {
        let f = Fake(); f.pendingBody = pending([("r1", "k1")]); f.claimStatus["r1"] = 503
        let got = Got()
        var st = tick(f, env: on, got: got)
        expect(got.ids.isEmpty, "PB-363: a claim that was not decided prepares nothing")
        f.claimStatus["r1"] = 200; f.log = []
        st = tick(f, env: on, state: st, got: got)
        expect(got.ids == ["r1"] && f.sent.last == "POST /v1/prep-requests/r1/complete", "PB-363: the next poll claims it and prepares")
    }

    // 7. every failure code: its body has the reason and nothing else
    for fail in P.Failure.allCases {
        let f = Fake(); f.pendingBody = pending([("r1", "k1")])
        _ = tick(f, env: on, prepare: { _ in .failed(fail) })
        expect(f.sent.last == "POST /v1/prep-requests/r1/failed", "PB-363: \(fail.rawValue): failed is sent")
        expect(f.log.last?.body == "{\"reason\":\"\(fail.rawValue)\"}", "PB-363: \(fail.rawValue): the body is the code only: \(f.log.last?.body ?? "")")
        expect(!f.sent.contains { $0.hasSuffix("/complete") }, "PB-363: \(fail.rawValue): not complete")
    }
    expect(Set(P.Failure.allCases.map { $0.rawValue }) == ["needs_setup", "no_credit", "busy", "not_signed_in", "error"], "PB-363: the closed set of codes")
    expect(P.failure(creditOut: true, setupMissing: true) == .noCredit && P.failure(creditOut: false, setupMissing: true) == .needsSetup
           && P.failure(creditOut: false, setupMissing: false) == .error, "PB-363: credit first, then setup, else error")

    // 8. local_only: no project, no sync, no server id or the phone switch off upload nothing; M2 and M3 are not local only
    expect(P.localOnly(projectGoes: false, hasProjectID: false, phoneSwitchOn: true, mode: .local), "PB-363: an event with no project is local only")
    expect(P.localOnly(projectGoes: false, hasProjectID: true, phoneSwitchOn: true, mode: .local), "PB-363: Sync off (or private by default) is local only")
    expect(P.localOnly(projectGoes: true, hasProjectID: false, phoneSwitchOn: true, mode: .local), "PB-363: the server gave no project id: local only")
    expect(P.localOnly(projectGoes: true, hasProjectID: true, phoneSwitchOn: false, mode: .local), "PB-363: the phone switch off: nothing is uploaded, local only")
    expect(!P.localOnly(projectGoes: true, hasProjectID: true, phoneSwitchOn: true, mode: .local), "PB-363: a syncing project uploads: not local only")
    expect(!P.localOnly(projectGoes: true, hasProjectID: true, phoneSwitchOn: true, mode: .server)
           && !P.localOnly(projectGoes: true, hasProjectID: true, phoneSwitchOn: false, mode: .serverCopy), "PB-363: M2 and M3 are read from the server: not local only")
    do {
        let f = Fake(); f.pendingBody = pending([("r1", "k1")])
        _ = tick(f, env: on, prepare: { _ in .done(localOnly: true) })
        expect(f.log.last?.body == "{\"local_only\":true,\"ran_on\":\"mac\"}", "PB-363: complete says local_only: \(f.log.last?.body ?? "")")
    }

    // 9. two requests in a row: one after the other, each claimed, prepared and reported before the next
    do {
        let f = Fake(); f.pendingBody = pending([("r1", "k1"), ("r2", "k2")])
        let got = Got()
        let st = tick(f, env: on, prepare: { $0.id == "r1" ? .done(localOnly: false) : .failed(.busy) }, got: got)
        expect(f.sent == ["GET /v1/prep-requests?pending",
                          "POST /v1/prep-requests/r1/claim", "POST /v1/prep-requests/r1/complete",
                          "POST /v1/prep-requests/r2/claim", "POST /v1/prep-requests/r2/failed"], "PB-363: two requests in a row, in order: \(f.sent)")
        expect(got.ids == ["r1", "r2"] && st.seen == ["r1", "r2"], "PB-363: both were prepared")
        f.log = []
        _ = tick(f, env: on, state: st)
        expect(f.sent == ["GET /v1/prep-requests?pending"], "PB-363: a request already answered is not run again")
    }

    // 10. an older server or the feature off: no claim, a slow retry
    for code in [404, 405, 501, 503] {
        let f = Fake(); f.pendingStatus = code
        let st = tick(f, env: on)
        expect(f.sent == ["GET /v1/prep-requests?pending"] && st.delay == P.Cadence.slowS, "PB-363: an older server (\(code)): one question, then every 10 minutes")
    }
    do {
        let f = Fake(); f.pendingBody = pending([("r1", "k1")], enabled: false)
        let st = tick(f, env: on)
        expect(f.sent == ["GET /v1/prep-requests?pending"] && st.delay == P.Cadence.slowS, "PB-363: the server says the phone preparation is off: no claim, slow retry")
        expect(P.parse(status: 200, body: pending([("r1", "k1")], enabled: true)) == .requests([.init(id: "r1", eventKey: "k1")], pollS: nil), "PB-363: enabled true is a normal answer")
    }

    // 11. a failing poll backs off and recovers
    do {
        let f = Fake(); f.pendingStatus = nil
        var st = tick(f, env: on)
        expect(st.failures == 1 && st.delay == 20, "PB-363: no network: back off to 20 s")
        st = tick(f, env: on, state: st)
        expect(st.failures == 2 && st.delay == 40, "PB-363: again: 40 s")
        f.pendingStatus = 401
        st = tick(f, env: on, state: st)
        expect(st.failures == 3, "PB-363: 401 is a trouble, not a stop")
        f.pendingStatus = 200; f.pendingBody = pending([])
        st = tick(f, env: on, state: st)
        expect(st.failures == 0 && st.delay == 10, "PB-363: an answer clears the back-off")
    }

    // 12. parsing: only well-formed sheet requests, each id once; a path-breaking id is dropped
    do {
        let body = try? JSONSerialization.data(withJSONObject: ["items": [
            ["id": "a", "event_key": "k"], ["id": "a", "event_key": "k"], ["id": "", "event_key": "k"], ["id": "b"],
            ["id": "c", "event_key": "k", "kind": "brief"], ["id": "x/../y", "event_key": "k"], ["id": "d", "event_key": "k", "kind": "sheet"]]])
        expect(P.parse(status: 200, body: body ?? Data()) == .requests([.init(id: "a", eventKey: "k"), .init(id: "d", eventKey: "k")], pollS: nil),
               "PB-363: malformed, repeated and other-kind requests are skipped")
        let old = try? JSONSerialization.data(withJSONObject: ["requests": [["id": "a", "event_key": "k"]]])
        expect(P.parse(status: 200, body: old ?? Data()) == .requests([], pollS: nil), "PB-365 fix 1: the list is the server's `items`, not `requests`")
        expect(P.parse(status: 200, body: Data("nope".utf8)) == .trouble && P.parse(status: nil, body: Data()) == .trouble, "PB-363: a broken answer is a trouble")
        expect(P.parse(status: 500, body: Data()) == .trouble && P.parse(status: 401, body: Data()) == .trouble, "PB-363: 5xx and 401 are a trouble")
    }

    // 13. waiting for the preparation: the state of the Mac -> the answer (fix round 1, B1). Only this run's own end,
    // noted after its mark for its own call id, says ready. The round-0 inline logic got rows a and b wrong: a read
    // `idle` (any runner busy counted) and answered `error` after the grace; b read the old prepBase as ready and sent
    // complete with the old sheet.
    let mine = UUID(), other = UUID()
    struct Row {
        let name: String; let notes: [(UUID, Bool, Bool)]; let before: [(UUID, Bool, Bool)]
        let running: Bool; let queued: Bool; let idleFor: Double; let started: Double; let want: String
    }
    // notes: (call id, ok, stopped) noted after the mark; before: noted before it (an older run of this event)
    let rows: [Row] = [
        Row(name: "a. another preparation starts right after this one", notes: [(mine, true, false)], before: [],
            running: false, queued: false, idleFor: 120, started: 300, want: "complete"),
        Row(name: "b. Stop, with an old ready of this event", notes: [(mine, false, true)], before: [(mine, true, false)],
            running: false, queued: false, idleFor: 1, started: 60, want: "error"),
        Row(name: "b2. an old ready of this event, this run not ended yet", notes: [], before: [(mine, true, false)],
            running: true, queued: false, idleFor: 0, started: 60, want: "wait"),
        Row(name: "c. an ordinary ready", notes: [(mine, true, false)], before: [],
            running: false, queued: false, idleFor: 1, started: 90, want: "complete"),
        Row(name: "c2. another call ended ready, this one waits in line", notes: [(other, true, false)], before: [],
            running: false, queued: true, idleFor: 0, started: 90, want: "wait"),
        Row(name: "d. a failure mark", notes: [(mine, false, false)], before: [],
            running: false, queued: false, idleFor: 1, started: 90, want: "error"),
        Row(name: "e. running for this call", notes: [], before: [], running: true, queued: false, idleFor: 0, started: 600, want: "wait"),
        Row(name: "g. nothing shown yet, inside the grace", notes: [], before: [], running: false, queued: false, idleFor: 5, started: 5, want: "wait"),
        Row(name: "h. a route switch gap after a long run", notes: [], before: [], running: false, queued: false, idleFor: 2, started: 900, want: "wait"),
        Row(name: "i. ended with no record, past the grace", notes: [], before: [], running: false, queued: false, idleFor: P.idleGraceS, started: 200, want: "error"),
        Row(name: "j. never ends", notes: [], before: [], running: true, queued: false, idleFor: 0, started: P.giveUpS, want: "error"),
    ]
    for r in rows {
        var rec = P.Finishes()
        for n in r.before { rec.note(n.0, ok: n.1, stopped: n.2) }
        let mark = rec.mark
        for n in r.notes { rec.note(n.0, ok: n.1, stopped: n.2) }
        let o = P.observe(finish: rec.finish(of: mine, after: mark), mineRunning: r.running, queued: r.queued)
        let got: String
        if let v = P.settled(o, idleFor: r.idleFor, started: r.started) {
            got = P.code(v, creditOut: false, setupMissing: false)?.rawValue ?? "complete"
        } else { got = "wait" }
        expect(got == r.want, "PB-363: \(r.name): \(got), want \(r.want)")
    }
    expect(P.observe(finish: .ok, mineRunning: true, queued: false) == .ready, "PB-363: a recorded end wins over a runner that already runs again")
    expect(P.code(.failed, creditOut: true, setupMissing: false) == .noCredit && P.code(.failed, creditOut: false, setupMissing: true) == .needsSetup
           && P.code(.stopped, creditOut: true, setupMissing: true) == .error && P.code(.done, creditOut: true, setupMissing: true) == nil,
           "PB-363: a failed run is credit, then setup; a Stop or a give-up is error; done is no failure")
    do {
        var rec = P.Finishes()
        rec.note(mine, ok: true, stopped: false)
        let m1 = rec.mark
        expect(rec.finish(of: mine, after: m1) == nil, "PB-363: an end noted before the mark is not this run's")
        rec.note(other, ok: false, stopped: false)
        expect(rec.finish(of: mine, after: m1) == nil && rec.finish(of: other, after: m1) == .failed, "PB-363: another call's end is not mine")
        rec.note(mine, ok: false, stopped: true)
        expect(rec.finish(of: mine, after: m1) == .stopped, "PB-363: this run's Stop is read")
    }

    // 13b. complete and failed: a lost answer or a 5xx is sent once more and logged; a 4xx is not sent again
    do {
        let f = Fake(); f.pendingBody = pending([("r1", "k1")]); f.reportStatus = [nil]
        let got = Got()
        _ = tick(f, env: on, got: got)
        expect(f.sent.filter { $0.hasSuffix("/complete") }.count == 2 && got.logs.contains("complete no network"), "PB-363: no answer to complete: once more, logged: \(f.sent) \(got.logs)")
    }
    do {
        let f = Fake(); f.pendingBody = pending([("r1", "k1")]); f.reportStatus = [503, 503]
        let got = Got()
        _ = tick(f, env: on, prepare: { _ in .failed(.busy) }, got: got)
        expect(f.sent.filter { $0.hasSuffix("/failed") }.count == 2 && got.logs == ["failed 503", "failed 503"], "PB-363: failed 5xx: twice at most: \(got.logs)")
    }
    do {
        let f = Fake(); f.pendingBody = pending([("r1", "k1")]); f.reportStatus = [409]
        let got = Got()
        _ = tick(f, env: on, got: got)
        expect(f.sent.filter { $0.hasSuffix("/complete") }.count == 1 && got.logs == ["complete 409"], "PB-363: a 4xx answer is not sent again")
    }

    // 14. nothing in a request but the ids and codes: no title, no text of the sheet
    let all = [String(data: P.claimBody(deviceID: dev), encoding: .utf8)!, String(data: P.completeBody(localOnly: true), encoding: .utf8)!]
        + P.Failure.allCases.map { String(data: P.failedBody($0), encoding: .utf8)! }
    expect(all.allSatisfy { !$0.contains("title") && !$0.contains("sheet") && !$0.contains("text") }, "PB-363: no title or text in any request body")
    expect(!all.contains { $0.contains("\u{2014}") }, "PB-363: no long dash")
    _ = uid
}

/// PB-365 (PB-29 P4, Mac side, spec 4.4 steps 6 and 8): a preparation the server made from the phone is only shown on the
/// Mac ("A preparation from the phone exists", with an Open button). The Mac never takes it in as its own sheet, never
/// overwrites its own, hides the notice once its own later preparation exists, and does not claim a request the person
/// chose the server for. Fake server and fake Mac, as in PB-363.
func phonePrepPB365() {
    typealias P = PhonePrep
    let dev = "22222222-2222-2222-2222-222222222222"
    // A strict fake of the server's Mac routes (pwa_prep.py on PB-364): the claim body must be exactly {"device": <own id>}
    // (422 otherwise, as the strict model does), a request that is `running_server` (the person chose the server) answers
    // 409 `closed`, and the pending answer is the server's `{enabled, poll_s, items}` plus the agreed P4 fields.
    final class Fake {
        let dev: String
        init(dev: String) { self.dev = dev }
        var log: [String] = []
        var pendingStatus: Int? = 200
        var pendingBody = Data()
        var running: Set<String> = []
        func send(_ m: String, _ p: String, _ b: Data?) -> (status: Int, body: Data)? {
            log.append(m + " " + p)
            if p == P.Contract.pendingPath { return pendingStatus.map { ($0, pendingBody) } }
            if p.hasSuffix("/claim") {
                let id = p.replacingOccurrences(of: "/v1/prep-requests/", with: "").replacingOccurrences(of: "/claim", with: "")
                let o = (b.flatMap { try? JSONSerialization.jsonObject(with: $0) } as? [String: Any]) ?? [:]
                guard o.count == 1, o["device"] as? String == dev else { return (422, Data()) }
                return (running.contains(id) ? 409 : 200, Data())
            }
            return (200, Data())
        }
    }
    final class Got { var ids: [String] = [] }
    func body(_ o: [String: Any]) -> Data { (try? JSONSerialization.data(withJSONObject: o)) ?? Data() }
    func tick(_ f: Fake, state: P.State = P.State(), got: Got) -> P.State {
        var out = state
        let sem = DispatchSemaphore(value: 0)
        let env = P.Env(callOn: false, signedIn: true, deviceID: dev)
        Task {
            out = await P.tick(env, state: state, send: { m, p, b in f.send(m, p, b) }, prepare: { r in
                got.ids.append(r.id); return .done(localOnly: false)
            })
            sem.signal()
        }
        sem.wait()
        return out
    }
    let t0 = Date(timeIntervalSince1970: 1_800_000_000)
    let iso = ISO8601DateFormatter().string(from: t0)
    let k1 = String(repeating: "a1", count: 32), k2 = String(repeating: "b2", count: 32), k4 = String(repeating: "d4", count: 32)
    let c9 = "01234567-89ab-cdef-0123-456789abcdef"   // a made-up id (0-9a-f in order), with letters so the lowercase check means something
    // an item as the server's `view(row, mac=True)` writes it (pwa_prep.py on PB-364)
    func item(_ id: String, _ key: String, state: String = "pending") -> [String: Any] {
        ["id": id, "event_key": key, "call_id": NSNull(), "kind": "sheet", "state": state, "reason": NSNull(), "ran_on": NSNull(),
         "local_only": false, "claim_deadline": iso, "created_at": iso, "updated_at": iso, "completed_at": NSNull(), "claimed_by": NSNull()]
    }
    // the pending answer: the server's fields, plus the P4 fields proposed for the server card (not served yet)
    func answer(_ items: [[String: Any]], serverPrep: Bool? = nil, preps: [[String: Any]]? = nil, enabled: Bool = true) -> Data {
        var o: [String: Any] = ["enabled": enabled, "poll_s": 10, "items": items]
        if let serverPrep { o["server_prep_enabled"] = serverPrep }
        if let preps { o["server_preps"] = preps }
        return body(o)
    }

    // 1. AC1: a server preparation of an event or a call is read from the poll answer, only with the P4 switch on
    do {
        let b = answer([], preps: [
            ["event_key": k1, "made_at": iso],
            ["call_id": c9, "made_at": iso],
            ["event_key": k2, "call_id": c9.uppercased()],               // both ids; a call id is kept lowercase
            ["note": "no id at all"],                                    // dropped
            ["event_key": "k1"], ["event_key": k1 + "/x"], ["call_id": "c9"],   // not a real key or id: dropped
        ])
        let l = P.parseServerPreps(status: 200, body: b)
        expect(l.count == 3, "PB-365: three notices, the ones without a well-formed id dropped: \(l.count)")
        expect(l.first?.eventKey == k1 && l.first?.madeAt == t0, "PB-365: event key and time read")
        expect(l.contains { $0.callID == c9 && $0.eventKey == nil }, "PB-365: a call-only notice")
        expect(l.last?.callID == c9 && l.last?.eventKey == k2, "PB-365: both ids, the call id lowercase")
        expect(P.parseServerPreps(status: 200, body: Data("junk".utf8)).isEmpty, "PB-365: a broken answer gives no notice")
        expect(P.parseServerPreps(status: 503, body: b).isEmpty && P.parseServerPreps(status: 404, body: b).isEmpty
               && P.parseServerPreps(status: nil, body: b).isEmpty, "PB-365: an older server or no answer gives no notice")
        expect(P.parseServerPreps(status: 200, body: answer([], preps: [["event_key": k1]], enabled: false)).isEmpty,
               "PB-365: the phone preparation off gives no notice")
        expect(P.parseServerPreps(status: 200, body: answer([], serverPrep: false, preps: [["event_key": k1, "made_at": iso]])).isEmpty,
               "PB-365 fix 1: the server preparation switch (P4) off gives no notice, even with a list")
        expect(P.parseServerPreps(status: 200, body: answer([], serverPrep: nil, preps: [["event_key": k1, "made_at": iso]])).count == 1,
               "PB-365 fix 1: a list without the switch field is read (the server sends it empty while P4 is off)")
        // the answer PB-364 really sends today: {enabled, poll_s, items}, no P4 fields
        expect(P.parseServerPreps(status: 200, body: answer([item("r1", k1)], serverPrep: nil)).isEmpty, "PB-365: today's server answer gives none")
    }
    // the list rides the poll's state; an older server or off clears it, a failed poll keeps it
    do {
        let f = Fake(dev: dev); f.pendingBody = answer([], preps: [["event_key": k1, "made_at": iso]])
        let got = Got()
        let s1 = tick(f, got: got)
        expect(s1.serverPreps.count == 1 && s1.serverPreps[0].eventKey == k1, "PB-365: the poll keeps the notices in its state")
        f.pendingStatus = 500
        let s2 = tick(f, state: s1, got: got)
        expect(s2.serverPreps == s1.serverPreps, "PB-365: a failed poll keeps what was known")
        f.pendingStatus = 404
        let s3 = tick(f, state: s2, got: got)
        expect(s3.serverPreps.isEmpty, "PB-365: an older server clears the notices")
        f.pendingStatus = 200; f.pendingBody = answer([], enabled: false)
        expect(tick(f, state: s1, got: got).serverPreps.isEmpty, "PB-365: the feature off clears the notices")
        f.pendingBody = answer([], serverPrep: false, preps: [["event_key": k1, "made_at": iso]])
        expect(tick(f, state: s1, got: got).serverPreps.isEmpty, "PB-365 fix 1: the P4 switch turned off clears the notices")
        expect(got.ids.isEmpty, "PB-365: a poll with no request prepared nothing")
    }

    // times: the server's formats and the sheet's formats parse to the same moment, so the line can go away
    expect(P.parseTime("2027-01-15T08:00:00Z") == t0, "PB-365: Z form")
    expect(P.parseTime("2027-01-15T08:00:00+00:00") == t0, "PB-365: +00:00 form")
    expect(P.parseTime("2027-01-15T08:00:00.123456+00:00") == t0, "PB-365: microseconds and +00:00")
    expect(P.parseTime("2027-01-15T08:00:00.5Z") == t0, "PB-365: a short fraction")
    expect(P.parseTime("2027-01-15T10:00:00+02:00") == t0, "PB-365: another offset")
    expect(P.parseTime("2027-01-15") != nil && P.parseTime("junk") == nil && P.parseTime(nil) == nil && P.parseTime("") == nil, "PB-365: a bare date, junk, nil")
    do {   // a Mac sheet built after the server's preparation, in the server's microsecond form, hides the line
        let sp2 = P.ServerPrep(eventKey: k1, callID: nil, madeAt: P.parseTime("2027-01-15T08:00:00.250000+00:00"))
        expect(!P.noticeShows(sp2, ownPreparedAt: P.parseTime("2027-01-15T08:05:00Z")), "PB-365: the Mac's later sheet hides the line across formats")
        expect(P.noticeShows(sp2, ownPreparedAt: P.parseTime("2027-01-15T07:59:00Z")), "PB-365: the Mac's earlier sheet keeps it")
    }
    // the Up next card's time: the sheet's own refreshed_at, else built_at (fix 1: never "now")
    expect(P.sheetTime(json: body(["built_at": "2027-01-15T07:00:00Z", "refreshed_at": "2027-01-15T08:00:00Z"])) == t0, "PB-365 fix 1: refreshed_at first")
    expect(P.sheetTime(json: body(["built_at": "2027-01-15T08:00:00Z"])) == t0, "PB-365 fix 1: else built_at")
    expect(P.sheetTime(json: body(["title": "x"])) == nil && P.sheetTime(json: Data("junk".utf8)) == nil, "PB-365 fix 1: no time, no own time")

    // 2. AC2 and AC3: when the notice shows (pure); a notice holds ids and a time only, so it cannot become a sheet
    let later = t0.addingTimeInterval(3600), earlier = t0.addingTimeInterval(-3600)
    let sp = P.ServerPrep(eventKey: k1, callID: nil, madeAt: t0)
    expect(P.noticeShows(sp, ownPreparedAt: nil), "PB-365: no own preparation: the notice shows")
    expect(P.noticeShows(sp, ownPreparedAt: earlier), "PB-365: the Mac's older preparation: the notice still shows (the person decides)")
    expect(!P.noticeShows(sp, ownPreparedAt: later), "PB-365: the Mac prepared later: its result wins, no notice")
    expect(!P.noticeShows(sp, ownPreparedAt: t0), "PB-365: the same moment counts as the Mac's")
    expect(P.noticeShows(P.ServerPrep(eventKey: k1, callID: nil, madeAt: nil), ownPreparedAt: nil), "PB-365: a server time unknown, no own preparation: show")
    expect(!P.noticeShows(P.ServerPrep(eventKey: k1, callID: nil, madeAt: nil), ownPreparedAt: earlier),
           "PB-365 fix 1: a server time unknown and the Mac has its own: the Mac's wins, the line goes away")
    let list = [sp, P.ServerPrep(eventKey: nil, callID: c9, madeAt: t0)]
    expect(P.notice(eventKey: k1, callID: nil, in: list, ownPreparedAt: nil) == sp, "PB-365: found by event key")
    expect(P.notice(eventKey: nil, callID: c9, in: list, ownPreparedAt: nil)?.callID == c9, "PB-365: found by call id")
    expect(P.notice(eventKey: k2, callID: "other", in: list, ownPreparedAt: nil) == nil, "PB-365: another event: none")
    expect(P.notice(eventKey: nil, callID: nil, in: list, ownPreparedAt: nil) == nil, "PB-365: no ids: none")
    expect(P.notice(eventKey: k1, callID: nil, in: list, ownPreparedAt: later) == nil, "PB-365: found but the Mac is later: none")
    // Open: the phone app routes by the hash only (app.js `where()`) and drops a query, so the ids go in the fragment
    let base = URL(string: "https://server.example.com")!
    expect(P.openURL(base: base, sp)?.absoluteString == "https://server.example.com/m/#/event/" + k1, "PB-365 fix 1: Open goes to the phone app's event page")
    expect(P.openURL(base: base, P.ServerPrep(eventKey: k1, callID: c9, madeAt: nil))?.absoluteString == "https://server.example.com/m/#/call/" + c9,
           "PB-365 fix 1: a call's page before an event's")
    expect(P.openURL(base: URL(string: "https://server.example.com/api/?x=1")!, sp)?.absoluteString == "https://server.example.com/api/m/#/event/" + k1,
           "PB-365 fix 1: a base with a path keeps it, a query is dropped")
    expect(P.openURL(base: base, P.ServerPrep(eventKey: nil, callID: nil, madeAt: nil)) == nil, "PB-365: no ids, no link")
    expect(P.openURL(base: base, P.ServerPrep(eventKey: "k1/../x", callID: "c9", madeAt: nil)) == nil, "PB-365 fix 1: an id that is not one: no link")
    expect(P.openURL(base: URL(string: "file:///tmp")!, sp) == nil, "PB-365 fix 1: only a web address")
    expect(P.isEventKey(k1) && !P.isEventKey(k1.uppercased()) && !P.isEventKey("k1") && !P.isEventKey(String(k1.dropLast())), "PB-365 fix 1: the event key is 64 lowercase hex")
    expect(P.isEventKey(PhoneCalendar.eventKey(userID: "11111111-1111-1111-1111-111111111111", sourceKey: "uid-1", start: t0)),
           "PB-365 fix 1: the key the Mac uploads is a well-formed key")
    expect(Mirror(reflecting: sp).children.map { $0.label ?? "" }.sorted() == ["callID", "eventKey", "madeAt"],
           "PB-365: a notice holds ids and a time, nothing of a sheet")

    // 3. AC4: a request the person chose the server for is never claimed, never prepared, never reported. Today's server
    // never lists a `running_server` request to the Mac (mac_list); if one is listed, the Mac skips it, and the server
    // refuses the claim with 409 `closed` anyway.
    do {
        let f = Fake(dev: dev)
        f.pendingBody = answer([item("r1", k1, state: "running_server"), item("r4", k4)])
        f.running = ["r1"]
        let got = Got()
        _ = tick(f, got: got)
        expect(f.log == ["GET /v1/prep-requests?pending", "POST /v1/prep-requests/r4/claim", "POST /v1/prep-requests/r4/complete"],
               "PB-365: only the request the server was not chosen for is claimed, on the server's real item shape: \(f.log)")
        expect(got.ids == ["r4"], "PB-365: only that one was prepared: \(got.ids)")
        if case .requests(let l, _) = P.parse(status: 200, body: f.pendingBody) {
            expect(l.map(\.chosenServer) == [true, false], "PB-365: chosen is read from the state running_server")
        } else { expect(false, "PB-365: the answer parses") }
    }
    // the server was chosen between the poll and the claim: 409 closed, no prepare, no complete, no failed
    do {
        let f = Fake(dev: dev)
        f.pendingBody = answer([item("r1", k1)])
        f.running = ["r1"]
        let got = Got()
        _ = tick(f, got: got)
        expect(f.log == ["GET /v1/prep-requests?pending", "POST /v1/prep-requests/r1/claim"] && got.ids.isEmpty,
               "PB-365: a claim the server refused as closed prepares and reports nothing: \(f.log)")
    }
    // the claim body is the one the strict server accepts (a `device_id` body was a 422, read as lost)
    do {
        let f = Fake(dev: dev); f.pendingBody = answer([item("r1", k1)])
        let got = Got()
        _ = tick(f, got: got)
        expect(got.ids == ["r1"] && f.log.last == "POST /v1/prep-requests/r1/complete", "PB-365 fix 1: the strict server accepts the claim: \(f.log)")
    }
    // a chosen request is skipped on every later poll too
    do {
        let f = Fake(dev: dev); f.pendingBody = answer([item("r1", k1, state: "running_server")])
        let got = Got()
        let s1 = tick(f, got: got)
        _ = tick(f, state: s1, got: got)
        expect(f.log.allSatisfy { !$0.contains("/claim") } && got.ids.isEmpty, "PB-365: a chosen request is never claimed on a later poll")
    }
    expect(P.Request(id: "a", eventKey: "b").chosenServer == false, "PB-365: a request without the flag is the Mac's to claim")

    // 4. texts: EN and UK together, no long dash
    let i18n = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .appendingPathComponent("Resources/i18n")
    for l in ["en", "uk"] {
        let j = (try? String(contentsOf: i18n.appendingPathComponent(l + ".json"), encoding: .utf8)) ?? ""
        expect(j.contains("\"phoneprep.serverExists\"") && j.contains("\"phoneprep.open\""), "PB-365: texts in \(l)")
        expect(!j.contains("\u{2014}"), "PB-365: no long dash in \(l)")
    }
}
