import Foundation
import LiveTipsCore

// PB-122 (SX3) integration block, pipeline PB-122-int-M (docs/specs/PB-122-int-integration.md section 4). Only this
// pipeline fills this stub; the runner in SX3Checks.swift already calls it.
//
// D8: preparation through the server downloads the selection with the worker op `fetch` (a fake worker and a fake
// server here, no network), offline has its own text, the server route's shape. D9: one M3 copy service per M3 project,
// dropped after a switch away, its passes over `mirror_check` and `mirror_sweep`. The app glue (M3Host, PrepRunner,
// the start line) is app code, so its lines are pinned.

private let intmPid = "44444444-4444-4444-4444-444444444444"
private let intmOrg = "55555555-5555-5555-5555-555555555555"
private let intmMe = "66666666-6666-6666-6666-666666666666"
private let intmOther = "77777777-7777-7777-7777-777777777777"
private let intmA = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
private let intmB = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
private let intmCall = "cccccccc-cccc-cccc-cccc-cccccccccccc"

private final class IntMWorker: @unchecked Sendable {
    private let lock = NSLock()
    private var cmds: [SX3Engine.Command] = []
    private var n = 0
    var failRel: String?
    var throwAll = false
    var mirror = SX3Engine.MirrorReport()
    var sent: [SX3Engine.Command] { lock.lock(); defer { lock.unlock() }; return cmds }
    func newID() -> String { lock.lock(); defer { lock.unlock() }; n += 1; return "m-\(n)" }
    func request(_ c: SX3Engine.Command) async throws -> SX3Engine.Event {
        lock.lock(); cmds.append(c); lock.unlock()
        if throwAll { throw URLError(.cannotConnectToHost) }
        switch c {
        case let .fetch(id, _, items, _, _, _):
            var f = SX3Engine.FetchedItems(); f.id = id
            for i in items {
                if i.rel == failRel { f.failed.append(SX3Engine.FailedItem(rel: i.rel, code: "hash_mismatch")) } else { f.done.append(i.rel) }
            }
            return .fetchedItems(f)
        case let .mirrorCheck(id, _, _), let .mirrorSweep(id, _, _):
            var m = mirror; m.id = id
            return .mirror(m)
        default:
            throw URLError(.badServerResponse)
        }
    }
}

private struct IntMDown: Error {}

private func intmJSON(_ o: Any) -> Data { (try? JSONSerialization.data(withJSONObject: o)) ?? Data() }

/// The server route's answer (`selection`, owner as an object).
private func intmSelection() -> Data {
    intmJSON(["org_id": intmOrg, "mode": "prepare", "project_id": intmPid, "truncated": false, "bytes_total": 150, "max_mb": 50, "items": [],
              "selection": [
                ["object_id": intmA, "kind": "transcript", "call_id": intmCall, "owner": ["user_id": intmMe, "name": "Mike"],
                 "reason": "series", "reasons": ["series"], "bytes": 100, "rank": 1.0],
                ["object_id": intmB, "kind": "notes", "call_id": NSNull(), "owner": ["user_id": intmOther, "name": "Emily"],
                 "reason": "entity", "reasons": ["entity"], "bytes": 50, "rank": 0.5],
              ]])
}

private func intmMeta(_ rels: [String: Any]) -> (String) async throws -> Data {
    return { id in
        guard let r = rels[id] else { throw IntMDown() }
        return intmJSON(["object_id": id, "kind": "transcript", "rel_path": r, "state": "confirmed"])
    }
}

func sx3CheckIntM() async {
    await intmPrep()
    await intmWire()
    await intmHost()
    intmSources()
}

// MARK: D8: preparation downloads through the worker

private func intmPrep() async {
    let support = "/Users/example/Library/Application Support/Pacenote"
    var p = Project(name: "Northwind", slug: "intm-northwind", root: "/Users/example/Projects/Northwind")
    p.storageMode = .server
    let ctx = ServerPrep.Context(title: "Weekly sync with Emily", date: Date(timeIntervalSince1970: 1_800_000_000), series: "weekly-sync",
                                 attendees: ["Mike", "Emily"], companies: ["Acme"])

    // failing first: the objects' id the resolver registered is the prep's project id (D5)
    SX3ProjectIDs.shared.clear()
    expect(ServerPrep.serverProjectID(p) == nil, "SX3 IntM: no id before the registration")
    SX3ProjectIDs.shared.remember(slug: p.slug, id: intmPid)
    expect(ServerPrep.serverProjectID(p) == intmPid, "SX3 IntM: ServerPrep falls back to the resolver's cached id (D5)")
    var linked = p; linked.orgProjectID = intmOrg
    expect(ServerPrep.serverProjectID(linked) == intmOrg, "SX3 IntM: an organization project's own id still wins")

    let call = ServerPrep.prepCallKey(callID: intmCall.uppercased(), title: ctx.title, date: ctx.date)
    expect(call == "prep/" + intmCall, "SX3 IntM: the upcoming call's key is the Up next id")
    let noID = ServerPrep.prepCallKey(callID: nil, title: "Weekly sync: Emily", date: ctx.date)
    expect(noID.hasPrefix("prep/2027-01-15-") && noID.hasSuffix("weekly-sync-emily") && !noID.contains("--"), "SX3 IntM: without an id, the day and the title: \(noID)")

    let rels: [String: Any] = [intmA: "live/2026-12-01-weekly-sync/transcript.md", intmB: "live/2026-12-02-acme/notes.md"]
    func backend(_ w: IntMWorker, meta: [String: Any] = rels, retrieve: (([String: Any]) async throws -> Data)? = nil) -> ServerPrep.Backend {
        ServerPrep.Backend(retrieve: retrieve ?? { _ in intmSelection() },
                           fetch: ServerPrep.workerFetch(ServerPrep.WorkerFetch(projectID: intmPid, call: call, me: intmMe, meta: intmMeta(meta),
                                                                                request: w.request, newID: w.newID)))
    }
    func run(_ b: ServerPrep.Backend) async -> ServerPrep.Outcome {
        await ServerPrep.run(project: p, flagOn: true, duringCall: false, context: ctx, call: nil, support: support, backend: b)
    }

    // the real fetch: both objects land in the workspace project folder, own at its path, a colleague's apart
    let w = IntMWorker()
    let out = await run(backend(w))
    let fetches = w.sent.compactMap { c -> (String, [SX3Engine.FetchItem], String, String, String)? in
        if case let .fetch(_, pid, items, dest, purpose, call) = c { return (pid, items, dest, purpose, call) }
        return nil
    }
    expect(out == .ready(ServerPrep.Report(downloaded: 2)), "SX3 IntM: a prep with the fake fetch lands the selection and is ready for the AI step: \(out)")
    expect(fetches.count == 2 && fetches.allSatisfy { $0.0 == intmPid && $0.2 == WorkspaceService.projectDir(p, support: support)
                                                       && $0.3 == "prep" && $0.4 == call },
           "SX3 IntM: one fetch op per object, into the workspace folder, purpose prep, the upcoming call's key")
    let landed = fetches.flatMap { $0.1.map(\.rel) }
    expect(landed == ["live/2026-12-01-weekly-sync/transcript.md", "from-team/77777777/live/2026-12-02-acme/notes.md"],
           "SX3 IntM: own material at its own path, a colleague's under from-team: \(landed)")
    expect(fetches.first?.1.first?.objectID == intmA, "SX3 IntM: the fetch names the object")
    if let c = w.sent.first, let o = (try? JSONSerialization.jsonObject(with: SX3Engine.encode(c))) as? [String: Any] {
        expect(o["op"] as? String == "fetch" && o["purpose"] as? String == "prep" && o["call"] as? String == call && (o["id"] as? String)?.isEmpty == false,
               "SX3 IntM: the fetch op on the wire (section 3)")
    } else { expect(false, "SX3 IntM: the fetch op encodes") }
    let entries = ["live/2026-12-01-weekly-sync/transcript.md": WorkspaceService.Entry(state: "downloaded", call: call, preparedAt: Date().timeIntervalSince1970)]
    expect(WorkspaceService.neededCalls(entries, now: Date()) == [call], "SX3 IntM: the app-start wipe keeps what was downloaded for the upcoming call")

    // all or nothing: a failed item, a worker that cannot answer, a metadata read that fails
    let wf = IntMWorker(); wf.failRel = "from-team/77777777/live/2026-12-02-acme/notes.md"
    let ofail = await run(backend(wf))
    expect(ofail == .needsServer(.download), "SX3 IntM: one item the worker could not land means no partial brief")
    let wt = IntMWorker(); wt.throwAll = true
    let othrow = await run(backend(wt))
    expect(othrow == .needsServer(.download), "SX3 IntM: a worker that does not answer means no partial brief")
    let wm = IntMWorker()
    let omissing = await run(backend(wm, meta: [intmA: rels[intmA]!]))
    expect(omissing == .needsServer(.download) && wm.sent.count == 1, "SX3 IntM: no metadata, no fetch for that object")
    // an unsafe or missing path never reaches the disk as it is
    let wu = IntMWorker()
    _ = await run(backend(wu, meta: [intmA: "../../etc/x", intmB: NSNull()]))
    let urels = wu.sent.compactMap { c -> String? in if case let .fetch(_, _, i, _, _, _) = c { return i.first?.rel }; return nil }
    expect(urels == ["from-server/transcript-aaaaaaaa", "from-team/77777777/notes-bbbbbbbb"], "SX3 IntM: a bad path gets a safe name: \(urels)")

    // offline has its own text; a refusal keeps the old one
    let woff = IntMWorker()
    let ooff = await run(backend(woff, retrieve: { _ in throw URLError(.notConnectedToInternet) }))
    expect(ooff == .needsServer(.offline) && woff.sent.isEmpty, "SX3 IntM: the server out of reach is offline, nothing is fetched")
    expect(ServerPrep.failureKey(.offline) == "workspace.needsServer.offline" && ServerPrep.failureKey(.retrieve) == ServerPrep.needsServerKey
           && ServerPrep.failureKey(.download) == "workspace.needsServer", "SX3 IntM: offline says workspace.needsServer.offline")
    let orefused = await run(backend(IntMWorker(), retrieve: { _ in throw IntMDown() }))
    expect(orefused == .needsServer(.retrieve), "SX3 IntM: a refusal is not offline")
    SX3ProjectIDs.shared.clear()
}

// MARK: the server route's shape

private final class IntMRequestBox: @unchecked Sendable {
    private let lock = NSLock()
    private var r: URLRequest?
    func set(_ v: URLRequest) { lock.lock(); r = v; lock.unlock() }
    func get() -> URLRequest? { lock.lock(); defer { lock.unlock() }; return r }
}

private func intmWire() async {
    let ctx = ServerPrep.Context(title: "Weekly sync", date: Date(timeIntervalSince1970: 1_800_000_000), series: "weekly-sync",
                                 attendees: ["Mike", "Emily", "---"], companies: ["Acme", "acme"],
                                 terms: ["bell\u{0007}ring"] + (1...35).map { "term \($0)" })
    let contract = ServerPrep.retrieveBody(projectID: intmPid, call: intmCall, context: ctx)
    let hex = String(repeating: "ab", count: 32)
    let wb = ServerPrep.wireBody(contract, seriesKey: hex)
    let names = wb["attendees"] as? [String] ?? [], terms = wb["terms"] as? [String] ?? []
    expect(wb["mode"] as? String == "prepare" && wb["context"] == nil && wb["call_id"] == nil && wb["project_id"] as? String == intmPid,
           "SX3 IntM: the route's body: mode prepare, no context, no call_id")
    expect(names == ["Mike", "Emily", "Acme"], "SX3 IntM: companies go with the attendees, once, no wordless name: \(names)")
    expect(terms.count == 30 && terms.first == "bell ring" && terms.last == "term 29" && !terms.contains { $0.unicodeScalars.contains { CharacterSet.controlCharacters.contains($0) } },
           "SX3 IntM: at most 30 terms, no control character")
    let win = wb["window"] as? [String: Any]
    expect(wb["title"] as? String == "Weekly sync" && win?["from"] as? String != nil && wb["as_of"] as? String != nil && wb["series_key"] as? String == hex,
           "SX3 IntM: title, window, as_of and the series key")
    expect(ServerPrep.wireBody(contract, seriesKey: "weekly-sync")["series_key"] == nil, "SX3 IntM: only an opaque series key goes")

    let base = URL(string: "https://server.invalid")!
    let seen = IntMRequestBox()
    let live = ServerPrep.liveRetrieveWire(base: base, orgID: intmOrg.uppercased(), seriesKey: nil, token: { "pna_TEST-ONLY" }, transport: { req in
        seen.set(req); return (intmSelection(), 200)
    })
    let data = try? await live(contract)
    let req = seen.get()
    let sent = req?.httpBody.flatMap { try? JSONSerialization.jsonObject(with: $0) } as? [String: Any] ?? [:]
    expect(req?.url?.absoluteString == "https://server.invalid/v1/retrieve?org_id=" + intmOrg && req?.httpMethod == "POST"
           && req?.value(forHTTPHeaderField: "Authorization") == "Bearer pna_TEST-ONLY" && sent["mode"] as? String == "prepare",
           "SX3 IntM: the real retrieve posts the route's body with the organization")
    let sel = data.flatMap(ServerPrep.parse)
    expect(sel?.objects.count == 2 && sel?.objects.first?.ownerID == intmMe && sel?.objects.first?.owner == "Mike"
           && sel?.objects.first?.callID == intmCall && sel?.objects.last?.callID == nil, "SX3 IntM: the route's selection is read")
    let noOrg = ServerPrep.liveRetrieveWire(base: base, orgID: "", seriesKey: nil, token: { "pna_TEST-ONLY" }, transport: { _ in (Data(), 200) })
    let noOrgData = try? await noOrg(contract)
    expect(noOrgData == nil, "SX3 IntM: no organization, no request")
    expect(ServerPrep.parse(Data(#"{"objects":{},"selection":[]}"#.utf8)) == nil && ServerPrep.parse(Data("{}".utf8)) == nil,
           "SX3 IntM: a broken answer is still not an empty selection")
    expect(RemoteOpen.metaPath(intmA) == "/v1/objects/" + intmA && RemoteOpen.metaPath("../x") == nil, "SX3 IntM: the metadata path")
}

// MARK: D9: the M3 host

private final class IntMNotes: @unchecked Sendable {
    private let lock = NSLock()
    private var n: [M3Copy.Notice] = []
    private var r: [[String]] = []
    func add(_ x: M3Copy.Notice) { lock.lock(); n.append(x); lock.unlock() }
    func removed(_ x: [String]) { lock.lock(); r.append(x); lock.unlock() }
    var notices: [M3Copy.Notice] { lock.lock(); defer { lock.unlock() }; return n }
}

private func intmHost() async {
    func proj(_ slug: String, _ mode: StorageMode) -> Project {
        var p = Project(name: slug, slug: slug, root: "/Users/example/Projects/" + slug); p.storageMode = mode; return p
    }
    let w = IntMWorker()
    var built: [String] = []
    func make(_ p: Project) -> M3CopyService {
        built.append(p.slug)
        return M3CopyService(projectID: p.slug, root: p.root, mode: p.storageMode, flagOn: true, overwrittenFolder: "/tmp/intm-overwritten",
                             choicesFile: nil, ports: M3Copy.workerPorts(projectID: { intmPid }, root: p.root, request: w.request, newID: w.newID,
                                                                         notify: { _ in }, removedChanged: { _ in }))
    }
    let reg = M3Registry()
    let all = [proj("intm-local", .local), proj("intm-server", .server), proj("intm-copy-a", .serverCopy), proj("intm-copy-b", .serverCopy)]

    // failing first: only M3 projects get a service
    let c1 = reg.reconcile(all, flagOn: true, make: make)
    expect(reg.slugs == ["intm-copy-a", "intm-copy-b"] && built == ["intm-copy-a", "intm-copy-b"] && c1.added.count == 2 && c1.dropped.isEmpty,
           "SX3 IntM: M3Host builds a service only for M3 projects")
    let again = reg.reconcile(all, flagOn: true, make: make)
    expect(again.added.isEmpty && again.dropped.isEmpty && built.count == 2, "SX3 IntM: the same projects build nothing new")

    // a switch away drops the service and stops it
    let a = reg.service(slug: "intm-copy-a")
    var switched = all; switched[2].storageMode = .server
    let c2 = reg.reconcile(switched, flagOn: true, make: make)
    expect(c2.dropped == ["intm-copy-a"] && reg.service(slug: "intm-copy-a") == nil && reg.slugs == ["intm-copy-b"], "SX3 IntM: a switch away drops the service")
    if let a {
        let pa = await a.pass(.watcher)
        expect(pa == .inert("flag_off") && !a.watching, "SX3 IntM: a dropped service runs no pass")
    } else { expect(false, "SX3 IntM: the M3 service existed") }
    var back = switched; back[2].storageMode = .serverCopy
    let c3 = reg.reconcile(back, flagOn: true, make: make)
    expect(c3.added.count == 1 && reg.slugs == ["intm-copy-a", "intm-copy-b"], "SX3 IntM: a switch back builds it again")
    var moved = back; moved[3].root = "/Users/example/Projects/elsewhere"
    let c4 = reg.reconcile(moved, flagOn: true, make: make)
    expect(c4.dropped == ["intm-copy-b"] && c4.added.first?.root == "/Users/example/Projects/elsewhere", "SX3 IntM: a moved folder gets a new service")
    let c5 = reg.reconcile(moved, flagOn: false, make: make)
    expect(reg.slugs.isEmpty && c5.dropped == ["intm-copy-a", "intm-copy-b"], "SX3 IntM: the flag off drops every copy")

    // D4 (fix round 1): only the read-back registry builds a copy. A `mode` m3 event whose ack failed leaves the
    // registry at M2: nothing is built, neither mid-switch nor at its end
    let d4 = M3Registry()
    var m2 = [proj("intm-d4", .server)]
    let n0 = built.count
    _ = d4.reconcile(d4.candidates(m2, leaving: [], build: false), flagOn: true, make: make)
    _ = d4.reconcile(d4.candidates(m2, leaving: [], build: true), flagOn: true, make: make)
    expect(d4.slugs.isEmpty && built.count == n0, "SX3 IntM: a mode event with a failed ack builds no copy")
    // the registry says M3 while the switch still runs (before adopt_copy): still nothing; at its end: the copy
    m2[0].storageMode = .serverCopy
    _ = d4.reconcile(d4.candidates(m2, leaving: [], build: false), flagOn: true, make: make)
    expect(d4.slugs.isEmpty && built.count == n0, "SX3 IntM: no copy is built in the middle of a switch")
    _ = d4.reconcile(d4.candidates(m2, leaving: [], build: true), flagOn: true, make: make)
    expect(d4.slugs == ["intm-d4"] && built.count == n0 + 1, "SX3 IntM: the copy appears once the registry says M3 and the switch ended")
    // a `mode` event out of M3 drops it early, even before the registry write lands, and does not rebuild it
    let early = d4.reconcile(d4.candidates(m2, leaving: ["intm-d4"], build: false), flagOn: true, make: make)
    _ = d4.reconcile(d4.candidates(m2, leaving: ["intm-d4"], build: true), flagOn: true, make: make)
    expect(early.dropped == ["intm-d4"] && d4.slugs.isEmpty && built.count == n0 + 1, "SX3 IntM: leaving M3 drops the copy early")
    // the switch away failed (ack ok:false, registry still M3, `state failed`): the early drop is undone (leaving cleared)
    _ = d4.reconcile(d4.candidates(m2, leaving: [], build: true), flagOn: true, make: make)
    expect(d4.slugs == ["intm-d4"] && built.count == n0 + 2, "SX3 IntM: a failed switch away gets its copy back")
    // memory says M3 but projects.json read back says M2 (the save failed, ack ok:false): no copy, the one there drops
    var disk = ProjectRegistry(); disk.projects = [proj("intm-d4", .server)]
    let rb = d4.reconcile(M3Registry.readBack(d4.candidates(m2, leaving: [], build: true), disk: disk), flagOn: true, make: make)
    expect(rb.dropped == ["intm-d4"] && d4.slugs.isEmpty && built.count == n0 + 2, "SX3 IntM: only the read-back projects.json builds a copy")
    disk.projects = [proj("intm-d4", .serverCopy)]
    _ = d4.reconcile(M3Registry.readBack(d4.candidates(m2, leaving: [], build: true), disk: disk), flagOn: true, make: make)
    expect(d4.slugs == ["intm-d4"], "SX3 IntM: the read-back M3 builds it")

    // the ports: mirror_check (and the sweep at app start), the event as one pass, the notice
    var m = SX3Engine.MirrorReport()
    m.restored = ["notes.md", "gone.md", "../bad"]
    m.overwritten = [SX3Engine.Overwritten(rel: "notes.md", aside: "/tmp/intm-overwritten/notes.md")]
    m.ownNew = ["new.pdf"]; m.ownRemoved = ["mine.pdf"]
    let pr = M3Copy.passResult(m)
    expect(pr.done && pr.restored == ["notes.md": "changed", "gone.md": "deleted"] && pr.aside["notes.md"] != nil && pr.uploaded == ["new.pdf"]
           && pr.ownStillOnServer == ["mine.pdf"], "SX3 IntM: the mirror event as one pass")
    let pw = IntMWorker(); pw.mirror = m
    let notes = IntMNotes()
    let root = "/Users/example/Projects/intm-copy"
    let svc = M3CopyService(projectID: "intm-copy", root: root, mode: .serverCopy, flagOn: true, overwrittenFolder: "/tmp/intm-overwritten",
                            choicesFile: nil, ports: M3Copy.workerPorts(projectID: { intmPid }, root: root, request: pw.request, newID: pw.newID,
                                                                        notify: notes.add, removedChanged: notes.removed))
    _ = await svc.appStarted()
    let ops = pw.sent.map { c -> String in
        switch c {
        case let .mirrorCheck(_, p, r): return p == intmPid && r == root ? "check" : "check?"
        case let .mirrorSweep(_, p, r): return p == intmPid && r == root ? "sweep" : "sweep?"
        default: return "other"
        }
    }
    expect(ops == ["check", "sweep"], "SX3 IntM: app start: mirror_check, then mirror_sweep, with the server id and the folder: \(ops)")
    expect(notes.notices == [.restored(file: "notes.md", folder: "/tmp/intm-overwritten", days: 30)] && svc.removed == ["mine.pdf"],
           "SX3 IntM: a restore is told once, the removed own file is listed")
    _ = await svc.beforePreparation()
    expect(pw.sent.count == 3, "SX3 IntM: before a preparation only mirror_check runs")
    let deleted = await svc.deleteFromServer("mine.pdf")
    expect(!deleted && svc.removed == ["mine.pdf"], "SX3 IntM: no delete op yet: the file stays listed")
    expect(M3Copy.restoredNoticeArgs(notes.notices[0]) == ["file": "notes.md", "days": "30"] && M3Copy.restoredNoticeKey == "storage.m3.restored.notice"
           && M3Copy.restoredNoticeArgs(.syncedFolder) == nil, "SX3 IntM: the notice fills storage.m3.restored.notice")
    let nw = IntMWorker()
    let noID = M3CopyService(projectID: "x", root: root, mode: .serverCopy, flagOn: true, overwrittenFolder: "/tmp/intm-overwritten", choicesFile: nil,
                             ports: M3Copy.workerPorts(projectID: { throw IntMDown() }, root: root, request: nw.request, newID: nw.newID,
                                                       notify: { _ in }, removedChanged: { _ in }))
    let onoid = await noID.appStarted()
    expect(onoid == .ran(nil) && nw.sent.isEmpty, "SX3 IntM: no server id, no op and no change")
}

// MARK: the app glue

private func intmSources() {
    let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    func src(_ f: String) -> String { (try? String(contentsOf: root.appendingPathComponent("LiveTips/\(f)"), encoding: .utf8)) ?? "" }
    let menu = src("MenuBar.swift"), host = src("M3Host.swift"), prep = src("PrepRunner.swift"), own = src("OwnFilesView.swift")
    expect(menu.components(separatedBy: "M3Host.shared.start()").count == 2, "SX3 IntM: one start line in the app delegate")
    expect(host.contains("SX3Service.shared.updates.sink") && host.contains("case let .mode(project, word) = e")
           && host.contains("registry.reconcile(projects, flagOn: flag)") && host.contains("Task.detached(priority: .utility)"),
           "SX3 IntM: M3Host follows the worker's events, off the main thread")
    expect(host.contains("registry.candidates(all, leaving: leaving, build: build)") && host.contains("await prev?.value")
           && host.contains("SettingsWindow.model.$registry") && host.contains("self?.refresh(build: true)") && !host.contains("reported["),
           "SX3 IntM: M3Host builds from the read-back registry only, one pass after another (D4)")
    expect(host.contains("s.startWatching()") && host.contains("await s.appStarted()") && host.contains("try await SX3Service.shared.request(c)")
           && host.contains("M3Copy.restoredSummary(") && host.contains("NoticeCenter.post("), "SX3 IntM: watcher, first pass, the worker ops and the user notification (PB-122-int-I: the app's own notice)")
    expect(prep.contains("ServerPrep.workerFetch(ServerPrep.WorkerFetch(") && prep.contains("ServerPrep.liveRetrieveWire(")
           && prep.contains("await M3Host.shared.beforePreparation(slug: project.slug)") && prep.contains("L(ServerPrep.failureKey(unreachable && f != .signedOut && f != .stopped ? .offline : f))")
           && prep.contains("err = self.start(r2, route: forced)"), "SX3 IntM: PrepRunner fetches, checks the copy first, then runs the AI step")
    expect(own.contains("L(M3Copy.restoredNoticeKey, a)") && own.contains("L(\"storage.overwritten.open\")") && own.contains("enum OwnFilesWindow"),
           "SX3 IntM: the copy page shows the restore notice and can be opened")
}
