import Foundation
import LiveTipsCore

// PB-280 (SX3 F2): retrieve works. One mode name with the server (`prepare` and `live`; the Python side and the contract are
// held to it by tools/tests/test_sx3_retrieve_mode.py), and the environment that lets a call's engine ask the server for a
// question the prepared material does not cover. Pure logic here; the engine's side is spikes/m0/tests/test_sx3_live_retrieve_pb280.py.

func sx3CheckPB280() async {
    expect(ServerPrep.wireMode == "prepare" && ServerPrep.liveMode == "live", "SX3 PB-280: the route's two mode words")
    let ctx = ServerPrep.Context(title: "Weekly sync", date: Date(timeIntervalSince1970: 1_800_000_000), series: "", attendees: [], companies: [])
    let contract = ServerPrep.retrieveBody(projectID: "11111111-1111-1111-1111-111111111111", call: nil, context: ctx)
    let wire = ServerPrep.wireBody(contract, seriesKey: nil)
    expect(contract["mode"] as? String == ServerPrep.wireMode && wire["mode"] as? String == ServerPrep.wireMode,
           "SX3 PB-280: the contract body and the wire body say the same mode word")

    var m1 = Project(name: "Orbit", slug: "orbit", root: "/Users/example/Projects/Orbit")
    m1.orgProjectID = "11111111-1111-1111-1111-111111111111"
    var m2 = m1; m2.storageMode = .server
    var m3 = m1; m3.storageMode = .serverCopy
    let base = URL(string: "https://server.invalid")!
    let org = "22222222-2222-2222-2222-222222222222", sid = "33333333-3333-3333-3333-333333333333"
    let now = Date(timeIntervalSince1970: 1_800_000_000), later = now.addingTimeInterval(900)
    func make(_ p: Project?, flag: Bool = true, tok: String? = "pna_TEST-ONLY", exp: Date? = later, sid s: String? = sid, org o: String = org,
              base b: URL = base) -> [String: String] {
        LiveRetrieveEnv.make(project: p, flagOn: flag, base: b, orgID: o, serverProjectID: s, token: tok, tokenExpires: exp, now: now)
    }
    let e2 = make(m2)
    expect(e2[LiveRetrieveEnv.base] == "https://server.invalid" && e2[LiveRetrieveEnv.org] == org && e2[LiveRetrieveEnv.project] == sid
           && e2[LiveRetrieveEnv.token] == "pna_TEST-ONLY" && e2[LiveRetrieveEnv.expires] == String(Int(later.timeIntervalSince1970)),
           "SX3 PB-280: an M2 call gets the live fallback's five values")
    expect(make(m3) == e2, "SX3 PB-280: M3 the same")
    let none: [String: String] = [:]
    expect(make(m1) == none && make(nil) == none && make(m2, flag: false) == none,
           "SX3 PB-280: M1, no project and the flag off give nothing (no request is possible)")
    expect(make(m2, tok: nil) == none && make(m2, tok: "") == none && make(m2, exp: nil) == none && make(m2, exp: now.addingTimeInterval(10)) == none
           && make(m2, exp: now.addingTimeInterval(-5)) == none, "SX3 PB-280: signed out or a token about to end gives nothing")
    expect(make(m2, sid: nil) == none && make(m2, sid: "nope") == none && make(m2, org: "") == none,
           "SX3 PB-280: no server project id or no organization gives nothing")
    expect(make(m2, base: URL(string: "http://example.com")!) == none && !make(m2, base: URL(string: "http://127.0.0.1:8000")!).isEmpty,
           "SX3 PB-280: plain http only to the local machine")
    var env = ProcessInfo.processInfo.environment
    for (k, v) in e2 { env[k] = v }
    let scrubbed = LiveRetrieveEnv.scrub(env)
    expect(LiveRetrieveEnv.all.allSatisfy { scrubbed[$0] == nil } && scrubbed["PATH"] == env["PATH"], "SX3 PB-280: scrub removes the five values only")

    // the app glue is pinned: the token reaches only the recorder's environment, never the start file
    let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    func src(_ f: String) -> String { (try? String(contentsOf: root.appendingPathComponent("LiveTips/\(f)"), encoding: .utf8)) ?? "" }
    let eng = src("CallEngine.swift"), snap = src("LiveRetrieveSnapshot.swift"), menu = src("MenuBar.swift")
    expect(eng.contains("env = LiveRetrieveEnv.scrub(env)") && eng.contains("LiveRetrieveSnapshot.shared.env(slug: liveRetrieveSlug)")
           && eng.contains("liveRetrieveSlug = project?.slug") && !eng.contains("PACENOTE_LIVE_TOKEN") && !eng.contains("live_token"),
           "SX3 PB-280: the tips engine gets the values by environment, scrubbed first, never through a file")
    expect(snap.contains("ServerPrep.applies(project, flagOn: flagOn, duringCall: false)") && snap.contains("acct.accessInHand")
           && snap.contains("Task.detached(priority: .utility)") && menu.contains("LiveRetrieveSnapshot.shared.refresh(slug: model.project?.slug)"),
           "SX3 PB-280: the snapshot is made off the main thread for an M2 or M3 project before the tips engine starts")
    // fix round 2: the call start reaches no server read, registration or token refresh (they write files on the main
    // thread: CompanyPlaybookSync.syncAll, PacenoteAccount.forget; PB-164 call graph)
    expect(!snap.contains("meNow()") && !snap.contains("accessToken()") && !snap.contains("serverProjectID(for:")
           && !snap.contains("evidenceUid"),
           "SX3 PB-280: the snapshot reads only the account, project id and token already in memory")
}
