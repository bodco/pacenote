import Foundation
import LiveTipsCore

/// PB-363 (PB-29 P3): the Mac prepares a call asked for on the phone. Poll and claim, every failure code, local_only,
/// no poll during a call, two requests in a row, an older server, a lost claim, the bodies, the cadence (the perf note).
func phonePrepPB363() {
    typealias P = PhonePrep
    let uid = "11111111-1111-1111-1111-111111111111", dev = "22222222-2222-2222-2222-222222222222"

    final class Got { var ids: [String] = [] }

    func pending(_ ids: [(String, String)], poll: Int? = nil, enabled: Bool? = nil) -> Data {
        var o: [String: Any] = ["requests": ids.map { ["id": $0.0, "event_key": $0.1, "kind": "sheet"] }]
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
        var sent: [String] { log.map { $0.method + " " + $0.path } }
        func send(_ m: String, _ p: String, _ b: Data?) -> (status: Int, body: Data)? {
            log.append((m, p, String(data: b ?? Data(), encoding: .utf8) ?? ""))
            if p == P.Contract.pendingPath { return pendingStatus.map { ($0, pendingBody) } }
            if p.hasSuffix("/claim") {
                let id = p.replacingOccurrences(of: "/v1/prep-requests/", with: "").replacingOccurrences(of: "/claim", with: "")
                return (claimStatus[id] ?? 200, Data())
            }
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
            })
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
        expect(f.log[1].body == "{\"device_id\":\"\(dev)\"}", "PB-363: the claim carries the device id")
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
        let body = try? JSONSerialization.data(withJSONObject: ["requests": [
            ["id": "a", "event_key": "k"], ["id": "a", "event_key": "k"], ["id": "", "event_key": "k"], ["id": "b"],
            ["id": "c", "event_key": "k", "kind": "brief"], ["id": "x/../y", "event_key": "k"], ["id": "d", "event_key": "k", "kind": "sheet"]]])
        expect(P.parse(status: 200, body: body ?? Data()) == .requests([.init(id: "a", eventKey: "k"), .init(id: "d", eventKey: "k")], pollS: nil),
               "PB-363: malformed, repeated and other-kind requests are skipped")
        expect(P.parse(status: 200, body: Data("nope".utf8)) == .trouble && P.parse(status: nil, body: Data()) == .trouble, "PB-363: a broken answer is a trouble")
        expect(P.parse(status: 500, body: Data()) == .trouble && P.parse(status: 401, body: Data()) == .trouble, "PB-363: 5xx and 401 are a trouble")
    }

    // 13. waiting for the preparation
    expect(P.settled(.ready, since: 1) == .done && P.settled(.failed, since: 1) == .failed, "PB-363: ready is done, failed is failed")
    expect(P.settled(.running, since: 600) == nil && P.settled(.queued, since: 600) == nil, "PB-363: running or queued: keep waiting")
    expect(P.settled(.idle, since: 5) == nil && P.settled(.idle, since: P.idleGraceS) == .failed, "PB-363: nothing shown after the grace: stopped, failed")
    expect(P.settled(.running, since: P.giveUpS) == .failed, "PB-363: a preparation never ends the wait forever")

    // 14. nothing in a request but the ids and codes: no title, no text of the sheet
    let all = [String(data: P.claimBody(deviceID: dev), encoding: .utf8)!, String(data: P.completeBody(localOnly: true), encoding: .utf8)!]
        + P.Failure.allCases.map { String(data: P.failedBody($0), encoding: .utf8)! }
    expect(all.allSatisfy { !$0.contains("title") && !$0.contains("sheet") && !$0.contains("text") }, "PB-363: no title or text in any request body")
    expect(!all.contains { $0.contains("\u{2014}") }, "PB-363: no long dash")
    _ = uid
}
