import Foundation
import LiveTipsCore

// PB-122 (SX3) app-T12: preparation through the server (spec 5.2, decision 7b). Counting fakes stand for the server and
// the core's download; nothing here touches a network. Staging-only: the real `retrieve` and the real encrypted download.

private final class Counter: @unchecked Sendable {
    private let lock = NSLock()
    private var r = 0, f = 0
    private var dirs: [String] = []
    var retrieves: Int { lock.lock(); defer { lock.unlock() }; return r }
    var fetches: Int { lock.lock(); defer { lock.unlock() }; return f }
    var fetchDirs: [String] { lock.lock(); defer { lock.unlock() }; return dirs }
    func retrieve() { lock.lock(); r += 1; lock.unlock() }
    func fetch(_ d: String) { lock.lock(); f += 1; dirs.append(d); lock.unlock() }
}

private struct Down: Error {}

private let t12A = "11111111-1111-1111-1111-111111111111"
private let t12B = "22222222-2222-2222-2222-222222222222"
private let t12Project = "33333333-3333-3333-3333-333333333333"

private func t12Answer(_ ids: [String], truncated: Bool = false) -> Data {
    let objs = ids.map { ["object_id": $0, "rev": 1, "kind": "transcript", "reason": "series", "owner": "Emily", "bytes": 120] as [String: Any] }
    return (try? JSONSerialization.data(withJSONObject: ["items": [], "objects": objs, "truncated": truncated])) ?? Data()
}

private func t12Backend(_ c: Counter, answer: Data? = nil, retrieveFails: Bool = false, failOn: String? = nil) -> ServerPrep.Backend {
    ServerPrep.Backend(
        retrieve: { _ in c.retrieve(); if retrieveFails { throw Down() }; return answer ?? t12Answer([t12A, t12B]) },
        fetch: { item, dir in c.fetch(dir); return item.objectID == failOn ? .failed("offline") : .ok })
}

func sx3CheckT12() async {
    let support = "/Users/example/Library/Application Support/Pacenote"
    var m1 = Project(name: "Orbit", slug: "orbit", root: "/Users/example/Projects/Orbit"); m1.orgProjectID = t12Project
    var m2 = m1; m2.storageMode = .server
    var m3 = m1; m3.storageMode = .serverCopy
    let ctx = ServerPrep.Context(title: "Weekly sync", date: Date(timeIntervalSince1970: 1_800_000_000), series: "weekly-sync",
                                 attendees: ["Mike", "Emily"], companies: ["Acme"])
    func run(_ p: Project?, flag: Bool = true, live: Bool = false, _ b: ServerPrep.Backend?, cancelled: @escaping () -> Bool = { false }) async -> ServerPrep.Outcome {
        await ServerPrep.run(project: p, flagOn: flag, duringCall: live, context: ctx, call: nil, support: support, backend: b, cancelled: cancelled)
    }

    // failing first: an M1 project makes no retrieve call; neither does a flag-off M2, a live call or an unknown project
    let c1 = Counter()
    let o1 = await run(m1, t12Backend(c1))
    expect(o1 == .notApplicable && c1.retrieves == 0 && c1.fetches == 0, "SX3 T12: an M1 project makes no retrieve call and downloads nothing")
    let c1b = Counter()
    let o1b = await run(m2, flag: false, t12Backend(c1b))
    let o1c = await run(m2, live: true, t12Backend(c1b))
    let o1d = await run(nil, t12Backend(c1b))
    expect(o1b == .notApplicable && o1c == .notApplicable && o1d == .notApplicable && c1b.retrieves == 0,
           "SX3 T12: the flag off, a live call and an unknown project make no retrieve call")

    // failing first: an M2 project with the server down says "needs the server" and builds nothing
    let c2 = Counter()
    let o2 = await run(m2, t12Backend(c2, retrieveFails: true))
    expect(o2 == .needsServer(.retrieve) && c2.retrieves == 1 && c2.fetches == 0, "SX3 T12: an M2 project with the server down needs the server")
    expect(ServerPrep.needsServerKey == "workspace.needsServer", "SX3 T12: the text is the app-T3 key")
    let o2b = await run(m3, t12Backend(Counter(), retrieveFails: true))
    expect(o2b == .needsServer(.retrieve), "SX3 T12: M3 the same")

    // one download fails: no partial brief, the whole run is "needs the server"
    let c3 = Counter()
    let o3 = await run(m2, t12Backend(c3, failOn: t12B))
    expect(o3 == .needsServer(.download) && c3.fetches == 2, "SX3 T12: a selection with one failed download is not ready")

    // a good run: both objects into the project's workspace folder, M2 and M3
    let c4 = Counter()
    let o4 = await run(m2, t12Backend(c4, answer: t12Answer([t12A, t12B], truncated: true)))
    expect(o4 == .ready(ServerPrep.Report(downloaded: 2, truncated: true, capApplied: false)) && c4.retrieves == 1 && c4.fetches == 2,
           "SX3 T12: an M2 preparation retrieves once and downloads the selection")
    expect(c4.fetchDirs.allSatisfy { $0 == support + "/workspace/" + WorkspaceService.projectID(m2) }, "SX3 T12: the selection goes into the project's workspace folder")
    let o4b = await run(m3, t12Backend(Counter()))
    expect(o4b == .ready(ServerPrep.Report(downloaded: 2)), "SX3 T12: an M3 preparation the same")
    let o4c = await run(m2, t12Backend(Counter(), answer: t12Answer([])))
    expect(o4c == .ready(ServerPrep.Report()), "SX3 T12: an empty selection is ready (the workspace material is what there is)")

    // answers outside the contract, no worker, no server id, a stop
    for bad in [Data("{}".utf8), Data("not json".utf8), Data(#"{"objects":[{"object_id":"x"}]}"#.utf8), Data(#"{"objects":{}}"#.utf8)] {
        let c = Counter()
        let o = await run(m2, t12Backend(c, answer: bad))
        expect(o == .needsServer(.badAnswer) && c.fetches == 0, "SX3 T12: a broken answer is not an empty selection")
    }
    let onb = await run(m2, nil)
    expect(onb == .needsServer(.noBackend), "SX3 T12: without a backend an M2 preparation needs the server (no folder walk)")
    var noid = m2; noid.orgProjectID = ""; noid.evidenceUid = "not-a-uuid"
    let cn = Counter()
    let onid = await run(noid, t12Backend(cn))
    expect(onid == .needsServer(.noProjectID) && cn.retrieves == 0, "SX3 T12: a project with no server id calls nothing")
    var viaStore = noid; viaStore.evidenceUid = t12Project.uppercased()
    expect(ServerPrep.serverProjectID(viaStore) == t12Project, "SX3 T12: the store id counts when it is a UUID")
    let cs = Counter()
    let ost = await run(m2, t12Backend(cs), cancelled: { true })
    expect(ost == .needsServer(.stopped) && cs.retrieves == 0, "SX3 T12: Stop before the call calls nothing")

    // the request body: the contract's fields, no empty lists, an invalid call id is dropped
    let body = ServerPrep.retrieveBody(projectID: t12Project, call: "nope", context: ctx)
    let cx = body["context"] as? [String: Any] ?? [:]
    expect(body["mode"] as? String == "prepare" && body["project_id"] as? String == t12Project && body["call_id"] == nil, "SX3 T12: the body is a prep request")
    expect(cx["title"] as? String == "Weekly sync" && cx["series"] as? String == "weekly-sync" && cx["terms"] == nil && cx["window"] != nil,
           "SX3 T12: the context carries the title, the series and the window, not empty lists")
    expect(ServerPrep.retrieveBody(projectID: t12Project, call: t12A.uppercased(), context: ctx)["call_id"] as? String == t12A, "SX3 T12: a call id is sent as a lower-case UUID")

    // fix round 1: the agenda and the sheet terms go into the context (spec 5.2 item 1)
    let terms = ServerPrep.terms(agenda: "Renewal pricing\nSecurity review, renewal PRICING; ", glossary: ["SSO", "Security review"])
    expect(terms == ["SSO", "Security review", "Renewal pricing"], "SX3 T12: terms are the glossary, then the agenda parts, each once")
    let long = ServerPrep.terms(agenda: (1...80).map { "t\($0)" }.joined(separator: ","), glossary: ["SSO"])
    expect(long.count == 50 && long.first == "SSO", "SX3 T12: a long agenda keeps the glossary")
    expect(ServerPrep.terms(agenda: (1...80).map { "t\($0)" }.joined(separator: ","), glossary: []).count == 50
           && ServerPrep.terms(agenda: String(repeating: "x", count: 200), glossary: []).first?.count == 80, "SX3 T12: terms are capped")
    var tctx = ctx; tctx.terms = terms
    let tcx = ServerPrep.retrieveBody(projectID: t12Project, call: nil, context: tctx)["context"] as? [String: Any] ?? [:]
    expect(tcx["terms"] as? [String] == terms, "SX3 T12: the request carries the terms")

    // fix round 1: the PrepRunner decision (forced model, the step already done, a live call, M1, the flag off)
    expect(ServerPrep.goesThroughServer(m2, flagOn: true, duringCall: false, forcedRoute: nil, serverDone: false)
           && ServerPrep.goesThroughServer(m3, flagOn: true, duringCall: false, forcedRoute: nil, serverDone: false), "SX3 T12: M2 and M3 go through the server")
    expect(!ServerPrep.goesThroughServer(m1, flagOn: true, duringCall: false, forcedRoute: nil, serverDone: false)
           && !ServerPrep.goesThroughServer(m2, flagOn: false, duringCall: false, forcedRoute: nil, serverDone: false)
           && !ServerPrep.goesThroughServer(m2, flagOn: true, duringCall: true, forcedRoute: nil, serverDone: false)
           && !ServerPrep.goesThroughServer(m2, flagOn: true, duringCall: false, forcedRoute: "codex", serverDone: false)
           && !ServerPrep.goesThroughServer(m2, flagOn: true, duringCall: false, forcedRoute: nil, serverDone: true),
           "SX3 T12: M1, the flag off, a live call, a forced model and a second pass skip the server step")

    // fix round 1: the download is not wired yet, so a non-empty selection needs the server and an empty one is ready
    let cnd = Counter()
    let nd = ServerPrep.Backend(retrieve: { _ in cnd.retrieve(); return t12Answer([t12A]) }, fetch: nil)
    let ond = await run(m2, nd)
    expect(ond == .needsServer(.noDownload) && cnd.retrieves == 1, "SX3 T12: no download step means no partial brief")
    let ondEmpty = await run(m2, ServerPrep.Backend(retrieve: { _ in t12Answer([]) }, fetch: nil))
    expect(ondEmpty == .ready(ServerPrep.Report()), "SX3 T12: an empty selection needs no download")

    // fix round 1: the real retrieve (a fake transport): the path, the method, the Bearer token, non-200 and signed out
    let base = URL(string: "https://server.invalid")!
    let seen = RequestBox()
    let live = ServerPrep.liveRetrieve(base: base, token: { "pna_TEST-ONLY" }, transport: { req in
        seen.set(req); return (t12Answer([]), 200)
    })
    let olive = await run(m2, ServerPrep.Backend(retrieve: live, fetch: nil))
    let req = seen.get()
    let sent = req?.httpBody.flatMap { try? JSONSerialization.jsonObject(with: $0) } as? [String: Any] ?? [:]
    expect(olive == .ready(ServerPrep.Report()) && req?.url?.absoluteString == "https://server.invalid/v1/retrieve" && req?.httpMethod == "POST"
           && req?.value(forHTTPHeaderField: "Authorization") == "Bearer pna_TEST-ONLY" && sent["mode"] as? String == "prepare"
           && sent["project_id"] as? String == t12Project, "SX3 T12: the real retrieve posts the prep body with the token")
    let refused = ServerPrep.liveRetrieve(base: base, token: { "pna_TEST-ONLY" }, transport: { _ in (Data("{}".utf8), 503) })
    let oref = await run(m2, ServerPrep.Backend(retrieve: refused, fetch: nil))
    expect(oref == .needsServer(.retrieve), "SX3 T12: a refused retrieve needs the server")
    let cso = Counter()
    let out = ServerPrep.liveRetrieve(base: base, token: { nil }, transport: { _ in cso.retrieve(); return (Data(), 200) })
    let oso = await run(m2, ServerPrep.Backend(retrieve: out, fetch: nil))
    expect(oso == .needsServer(.signedOut) && cso.retrieves == 0, "SX3 T12: signed out sends nothing")
}

private final class RequestBox: @unchecked Sendable {
    private let lock = NSLock()
    private var r: URLRequest?
    func set(_ v: URLRequest) { lock.lock(); r = v; lock.unlock() }
    func get() -> URLRequest? { lock.lock(); defer { lock.unlock() }; return r }
}
