import Foundation
import LiveTipsCore

// PB-122 (SX3) integration block, pipeline PB-122-int-P (docs/specs/PB-122-int-integration.md section 4). Only this
// pipeline fills this stub; the runner in SX3Checks.swift already calls it.
// Failing first: the ops and events of section 3, the hub that matches answers by id (SX3Hub), the mode_ack of D4, the
// project id cache of D5 and the texts of section 5 do not exist on the base. Only TEST-ONLY values; no Keychain, no
// network, no registry of the person.
func sx3CheckIntP() async {
    sx3IntPEncode()
    sx3IntPDecode()
    await sx3IntPMatching()
    await sx3IntPTimeout()
    await sx3IntPModeAck()
    await sx3IntPProjectIDs()
    await sx3IntPFakeWorker()
    sx3IntPTexts()
    sx3IntPSources()
    sx3IntPRestartGate()
}

private final class IntPLog<T>: @unchecked Sendable {
    private let lock = NSLock()
    private var items: [T] = []
    func add(_ t: T) { lock.lock(); items.append(t); lock.unlock() }
    var all: [T] { lock.lock(); defer { lock.unlock() }; return items }
}

private func intpWait(_ seconds: Double, _ cond: () -> Bool) async -> Bool {
    let end = Date().addingTimeInterval(seconds)
    while Date() < end {
        if cond() { return true }
        try? await Task.sleep(nanoseconds: 20_000_000)
    }
    return cond()
}

private func intpObj(_ d: Data) -> [String: Any] {
    expect(d.last == 10 && !d.dropLast().contains(10), "SX3 IntP: one JSON object per line")
    return ((try? JSONSerialization.jsonObject(with: d)) as? [String: Any]) ?? [:]
}

private func intpResult(_ hub: SX3Hub, _ c: SX3Engine.Command, timeout: Double?) async -> Result<SX3Engine.Event, SX3Hub.Failure> {
    do { return .success(try await hub.request(c, timeout: timeout)) } catch { return .failure((error as? SX3Hub.Failure) ?? .notRunning) }
}

/// Every new op of section 3 with its fields; the mode words on the wire are m1, m2, m3.
func sx3IntPEncode() {
    expect(SX3Engine.wire(.local) == "m1" && SX3Engine.wire(.server) == "m2" && SX3Engine.wire(.serverCopy) == "m3", "SX3 IntP: the wire mode words")
    expect(SX3Engine.mode(wire: "m1") == .local && SX3Engine.mode(wire: "m2") == .server && SX3Engine.mode(wire: "m3") == .serverCopy
           && SX3Engine.mode(wire: "server") == nil && SX3Engine.mode(wire: "M2") == nil, "SX3 IntP: a wire word reads back, anything else is unknown")

    var excl = SyncExclusions(patterns: ["*.log"]); excl.excludeFileMB = nil
    let st = intpObj(SX3Engine.encode(.migrate(id: "a1", project: "srv-1", root: "/p/orbit", slug: "orbit", target: .server, dryRun: true, exclusions: excl)))
    let ex = st["exclusions"] as? [String: Any] ?? [:]
    expect(st["op"] as? String == "start" && st["id"] as? String == "a1" && st["project"] as? String == "srv-1" && st["root"] as? String == "/p/orbit"
           && st["slug"] as? String == "orbit" && st["target"] as? String == "m2" && st["dry_run"] as? Bool == true,
           "SX3 IntP: the extended start carries id, project, root, slug, target and dry_run")
    expect(ex["patterns"] as? [String] == ["*.log"] && ex["archive_exts"] as? [String] == SyncExclusions.defaultArchiveExts
           && (ex["exclude_archive_mb"] as? Double) == SyncExclusions.defaultArchiveMB && ex["exclude_file_mb"] is NSNull,
           "SX3 IntP: the exclusions go as Exclusions.from_dict reads them, a switched-off limit as null")
    let st3 = intpObj(SX3Engine.encode(.migrate(id: "a2", project: "srv-1", root: "/p/orbit", slug: "orbit", target: .serverCopy, dryRun: false, exclusions: nil)))
    expect(st3["target"] as? String == "m3" && st3["dry_run"] as? Bool == false && st3["exclusions"] == nil, "SX3 IntP: a real move to M3 without exclusions")
    // protocol v1 stays as it was
    let v1 = intpObj(SX3Engine.encode(.start(project: "orbit", dryRun: true)))
    expect(v1["id"] == nil && v1["target"] == nil && SX3Engine.Command.start(project: "orbit", dryRun: true).id == nil, "SX3 IntP: the v1 start has no id")

    func has(_ c: SX3Engine.Command, _ op: String, _ fields: [String: String]) -> Bool {
        let o = intpObj(SX3Engine.encode(c))
        return o["op"] as? String == op && fields.allSatisfy { o[$0.key] as? String == $0.value }
    }
    expect(has(.fetched(id: "f1", ref: "calls/a.m4a", path: "/tmp/a.m4a"), "fetched", ["id": "f1", "ref": "calls/a.m4a", "path": "/tmp/a.m4a"]),
           "SX3 IntP: fetched")
    expect(has(.deletePlan(id: "d1", project: "srv-1", root: "/p/orbit"), "delete_plan", ["id": "d1", "project": "srv-1", "root": "/p/orbit"]),
           "SX3 IntP: delete_plan")
    expect(has(.deleteApply(id: "d2", project: "srv-1", root: "/p/orbit", planID: "pl-1"), "delete_apply",
               ["id": "d2", "project": "srv-1", "root": "/p/orbit", "plan_id": "pl-1"]), "SX3 IntP: delete_apply")
    expect(has(.switchPlan(id: "s1", project: "srv-1", root: "/p/orbit", from: .server, to: .serverCopy), "switch_plan",
               ["id": "s1", "project": "srv-1", "root": "/p/orbit", "from": "m2", "to": "m3"]), "SX3 IntP: switch_plan")
    expect(has(.switchMode(id: "s2", project: "srv-1", root: "/p/orbit", from: .serverCopy, to: .local, planID: "pl-2"), "switch",
               ["id": "s2", "project": "srv-1", "root": "/p/orbit", "from": "m3", "to": "m1", "plan_id": "pl-2"]), "SX3 IntP: switch")
    expect(has(.uploadPending(id: "u1", project: "srv-1", workspace: "/s/workspace/srv-1"), "upload_pending",
               ["id": "u1", "project": "srv-1", "workspace": "/s/workspace/srv-1"]), "SX3 IntP: upload_pending")
    let fe = intpObj(SX3Engine.encode(.fetch(id: "g1", project: "srv-1", items: [.init(objectID: "o1", rel: "calls/a.md"), .init(objectID: "o2", rel: "b.md")],
                                            dest: "/s/workspace/srv-1", purpose: "prep", call: "2026-12-16 10-00 Mike")))
    let items = (fe["items"] as? [[String: Any]]) ?? []
    expect(fe["op"] as? String == "fetch" && fe["id"] as? String == "g1" && fe["purpose"] as? String == "prep" && fe["dest"] as? String == "/s/workspace/srv-1"
           && fe["call"] as? String == "2026-12-16 10-00 Mike" && items.count == 2 && items[0]["object_id"] as? String == "o1"
           && items[0]["rel"] as? String == "calls/a.md" && items[1]["object_id"] as? String == "o2", "SX3 IntP: fetch with its items")
    expect(has(.mirrorCheck(id: "m1", project: "srv-1", root: "/p/orbit"), "mirror_check", ["id": "m1", "project": "srv-1", "root": "/p/orbit"])
           && has(.mirrorSweep(id: "m2", project: "srv-1", root: "/p/orbit"), "mirror_sweep", ["id": "m2", "project": "srv-1", "root": "/p/orbit"]),
           "SX3 IntP: mirror_check, mirror_sweep")
    let ack = intpObj(SX3Engine.encode(.modeAck(project: "srv-1", mode: "m2", ok: true)))
    expect(ack["op"] as? String == "mode_ack" && ack["project"] as? String == "srv-1" && ack["mode"] as? String == "m2" && ack["ok"] as? Bool == true
           && ack["id"] == nil, "SX3 IntP: mode_ack")
    // which ops wait for an answer
    expect(SX3Engine.Command.deletePlan(id: "x", project: "p", root: "r").answered && !SX3Engine.Command.fetched(id: "x", ref: "r", path: "p").answered
           && !SX3Engine.Command.modeAck(project: "p", mode: "m1", ok: true).answered && !SX3Engine.Command.resume.answered,
           "SX3 IntP: fetched and mode_ack are one way")
}

/// Every new event of section 3; an unknown event is still ignored and the line's id is read.
func sx3IntPDecode() {
    func msg(_ s: String) -> SX3Engine.Message? { SX3Engine.message(Data(s.utf8)) }
    var dry = SX3Engine.DryRun(); dry.id = "a1"; dry.files = 3; dry.bytes = 300; dry.recordingBytes = 200
    dry.excluded = [.init(rule: "*.log", files: 1, bytes: 10)]; dry.removeFiles = 2; dry.removeBytes = 250; dry.syncedFolders = ["/Users/example/Dropbox/orbit"]
    expect(msg(#"{"event":"dry_run","id":"a1","files":3,"bytes":300,"recording_bytes":200,"excluded":[{"rule":"*.log","files":1,"bytes":10}],"remove_files":2,"remove_bytes":250,"synced_folders":["/Users/example/Dropbox/orbit"],"new_field":1}"#)
           == SX3Engine.Message(id: "a1", event: .dryRun(dry)), "SX3 IntP: dry_run, an extra field ignored")
    var dp = SX3Engine.DeletePlan(); dp.id = "d1"; dp.planID = "pl-1"; dp.files = 4; dp.bytes = 40; dp.blockers = ["pending_upload"]
    expect(msg(#"{"event":"delete_plan","id":"d1","plan_id":"pl-1","files":4,"bytes":40,"blockers":["pending_upload"]}"#)?.event == .deletePlan(dp),
           "SX3 IntP: delete_plan")
    var del = SX3Engine.Deleted(); del.id = "d2"; del.files = 4; del.bytes = 40
    expect(msg(#"{"event":"deleted","id":"d2","files":4,"bytes":40}"#)?.event == .deleted(del), "SX3 IntP: deleted")
    var sp = SX3Engine.SwitchPlan(); sp.id = "s1"; sp.planID = "pl-2"; sp.files = 5; sp.bytes = 50; sp.expired = 1; sp.changed = 2; sp.blockers = ["other_mac_pending"]
    expect(msg(#"{"event":"switch_plan","id":"s1","plan_id":"pl-2","files":5,"bytes":50,"expired":1,"changed":2,"blockers":["other_mac_pending"]}"#)?.event == .switchPlan(sp),
           "SX3 IntP: switch_plan")
    expect(msg(#"{"event":"switch_plan","id":"s1","plan_id":"pl-2","files":5,"bytes":50,"expired":["a"],"changed":["b","c"],"blockers":["other_mac_pending"]}"#)?.event == .switchPlan(sp),
           "SX3 IntP: switch_plan lists of expired and changed files read as counts")
    expect(msg(#"{"event":"mode","project":"srv-1","mode":"m3"}"#) == SX3Engine.Message(id: nil, event: .mode(project: "srv-1", mode: "m3"))
           && msg(#"{"event":"mode","project":"srv-1","mode":"cloud"}"#)?.event == .mode(project: "srv-1", mode: "cloud")
           && msg(#"{"event":"mode","mode":"m3"}"#) == nil, "SX3 IntP: mode, an unknown word kept for the ack, no project ignored")
    var pe = SX3Engine.Pending(); pe.id = "u1"; pe.project = "srv-1"; pe.files = 6; pe.calls = 2; pe.confirmed = 4; pe.oldest = "2026-12-16T10:00:00Z"
    expect(msg(#"{"event":"pending","id":"u1","project":"srv-1","files":6,"calls":2,"confirmed":4,"oldest":"2026-12-16T10:00:00Z"}"#)?.event == .pending(pe),
           "SX3 IntP: pending")
    pe.oldest = nil
    expect(msg(#"{"event":"pending","id":"u1","project":"srv-1","files":6,"calls":2,"confirmed":4,"oldest":null}"#)?.event == .pending(pe), "SX3 IntP: pending with nothing old")
    var fi = SX3Engine.FetchedItems(); fi.id = "g1"; fi.done = ["calls/a.md"]; fi.failed = [.init(rel: "b.md", code: "not_found")]
    expect(msg(#"{"event":"fetched_items","id":"g1","done":["calls/a.md"],"failed":[{"rel":"b.md","code":"not_found"}]}"#)?.event == .fetchedItems(fi),
           "SX3 IntP: fetched_items")
    var mr = SX3Engine.MirrorReport(); mr.id = "m1"; mr.restored = ["notes.md"]; mr.overwritten = [.init(rel: "notes.md", aside: "/s/sx3/overwritten/srv-1/notes.md")]
    mr.ownNew = ["mine.md"]; mr.ownRemoved = ["gone.md"]
    expect(msg(#"{"event":"mirror","id":"m1","restored":["notes.md"],"overwritten":[{"rel":"notes.md","aside":"/s/sx3/overwritten/srv-1/notes.md"}],"own_new":["mine.md"],"own_removed":["gone.md"]}"#)?.event == .mirror(mr),
           "SX3 IntP: mirror")
    // the id of v1 events, unknown events, the old decoder
    expect(msg(#"{"event":"state","id":"a2","state":"done"}"#) == SX3Engine.Message(id: "a2", event: .state("done", reason: nil))
           && msg(#"{"event":"error","id":"a2","code":"refused","message":"x"}"#)?.id == "a2"
           && msg(#"{"event":"progress","files_done":1}"#)?.id == nil && msg(#"{"event":"state","id":"","state":"done"}"#)?.id == nil,
           "SX3 IntP: the id of a state or error line, none when empty")
    expect(msg(#"{"event":"brand_new","id":"a1"}"#) == nil && SX3Engine.event(Data(#"{"event":"brand_new"}"#.utf8)) == nil, "SX3 IntP: an unknown event is still ignored")
    expect(SX3Engine.event(Data(#"{"event":"deleted","id":"d2","files":4,"bytes":40}"#.utf8)) == .deleted(del), "SX3 IntP: event(_:) reads the new events too")
    expect(SX3Engine.protocolVersion == 1, "SX3 IntP: the protocol stays v1")
    // a new event leaves the status of the migration screen alone
    var s = SX3Engine.Status(); s.apply(.ready(version: 1)); let before = s
    s.apply(.mode(project: "srv-1", mode: "m2")); s.apply(.pending(pe)); s.apply(.mirror(mr))
    expect(s == before, "SX3 IntP: the new events do not change the migration status")
}

private func intpPorts(_ modes: IntPLog<String>, store: NSMutableDictionary, readOverride: StorageMode?? = nil) -> SX3Hub.ModePorts {
    SX3Hub.ModePorts(slug: { id in id == "srv-1" ? "orbit" : nil },
                     write: { slug, m in
                         modes.add("write \(slug) \(SX3Engine.wire(m))")
                         guard store[slug] != nil else { return false }
                         store[slug] = m.rawValue; return true
                     },
                     read: { slug in
                         modes.add("read \(slug)")
                         if let o = readOverride { return o }
                         return (store[slug] as? String).map { StorageMode.parse($0) }
                     })
}

/// Answers are matched by id: out of order, a progress with the id does not end the wait, an error with the id refuses,
/// the exit ends every wait, an op without an answer is refused at once.
func sx3IntPMatching() async {
    let sent = IntPLog<SX3Engine.Command>(), updates = IntPLog<SX3Engine.Event>()
    let store = NSMutableDictionary(dictionary: ["orbit": "local"])
    let hub = SX3Hub(idPrefix: "t", send: { sent.add($0); return true }, mode: intpPorts(IntPLog<String>(), store: store), onUpdate: { updates.add($0) })
    let id1 = hub.newID(), id2 = hub.newID()
    expect(id1 == "t-1" && id2 == "t-2" && id1 != id2, "SX3 IntP: each op gets its own id")
    async let a = intpResult(hub, .deletePlan(id: id1, project: "srv-1", root: "/p/orbit"), timeout: 10)
    async let b = intpResult(hub, .mirrorCheck(id: id2, project: "srv-1", root: "/p/orbit"), timeout: 10)
    let both = await intpWait(5) { hub.waitingCount == 2 }
    expect(both && sent.all.count == 2, "SX3 IntP: both ops are sent and wait")
    var mr = SX3Engine.MirrorReport(); mr.id = id2; mr.restored = ["notes.md"]
    var dp = SX3Engine.DeletePlan(); dp.id = id1; dp.planID = "pl-1"
    hub.receive(id: id2, event: .mirror(mr))                                       // the second answers first
    hub.receive(id: id1, event: .progress(.init(filesDone: 1, filesTotal: 2)))     // progress: still waiting
    hub.receive(id: nil, event: .deletePlan(dp))                                   // no id: answers nothing
    hub.receive(id: "t-99", event: .deletePlan(dp))                                // another id: answers nothing
    expect(hub.waitingCount == 1, "SX3 IntP: only the matching id ends a wait, a progress does not")
    hub.receive(id: id1, event: .deletePlan(dp))
    let (ra, rb) = await (a, b)
    expect(ra == .success(.deletePlan(dp)) && rb == .success(.mirror(mr)), "SX3 IntP: each op got its own answer, out of order")
    hub.receive(id: id1, event: .deletePlan(dp))                                   // a repeat answers nothing and does not crash
    expect(hub.waitingCount == 0, "SX3 IntP: nothing left waiting")
    expect(updates.all.contains(.mirror(mr)) && updates.all.contains(.progress(.init(filesDone: 1, filesTotal: 2)))
           && !updates.all.contains(.deletePlan(dp)), "SX3 IntP: progress and mirror are passed on, plans only to their op")

    // a long op ends with its state; an error with the id refuses it
    let id3 = hub.newID(), id4 = hub.newID()
    async let c = intpResult(hub, .migrate(id: id3, project: "srv-1", root: "/p/orbit", slug: "orbit", target: .server, dryRun: false, exclusions: nil), timeout: nil)
    async let d = intpResult(hub, .switchPlan(id: id4, project: "srv-1", root: "/p/orbit", from: .server, to: .local), timeout: 10)
    _ = await intpWait(5) { hub.waitingCount == 2 }
    hub.receive(id: id3, event: .state("running", reason: nil))
    hub.receive(id: id3, event: .state("paused", reason: "call"))
    hub.receive(id: id4, event: .error(code: "other_mac_pending", message: "another Mac"))
    _ = await intpWait(5) { hub.waitingCount == 1 }
    expect(hub.waitingCount == 1, "SX3 IntP: running and paused do not end a move")
    hub.receive(id: id3, event: .state("done", reason: nil))
    let (rc, rd) = await (c, d)
    expect(rc == .success(.state("done", reason: nil)), "SX3 IntP: a move ends with its state done")
    expect(rd == .failure(.refused(code: "other_mac_pending", message: "another Mac")), "SX3 IntP: an error with the id refuses the op")
    expect(SX3Engine.Command.migrate(id: "x", project: "p", root: "r", slug: "s", target: .server, dryRun: false, exclusions: nil).longRunning
           && SX3Engine.Command.switchMode(id: "x", project: "p", root: "r", from: .server, to: .local, planID: "pl").longRunning
           && !SX3Engine.Command.migrate(id: "x", project: "p", root: "r", slug: "s", target: .server, dryRun: true, exclusions: nil).longRunning
           && !SX3Engine.Command.switchPlan(id: "x", project: "p", root: "r", from: .server, to: .local).longRunning,
           "SX3 IntP: a real move and a switch have no default timeout")
    // a worker that ends a move without the id ends the one long op that waits, never a short one
    let id6 = hub.newID(), id7 = hub.newID()
    async let g = intpResult(hub, .switchMode(id: id6, project: "srv-1", root: "/p/orbit", from: .server, to: .local, planID: "pl"), timeout: nil)
    async let h = intpResult(hub, .switchPlan(id: id7, project: "srv-1", root: "/p/orbit", from: .server, to: .local), timeout: 10)
    _ = await intpWait(5) { hub.waitingCount == 2 }
    hub.receive(id: nil, event: .state("failed", reason: "checksum"))
    _ = await intpWait(5) { hub.waitingCount == 1 }
    expect(hub.waitingCount == 1, "SX3 IntP: an id-less state ends only the long op")
    var sp = SX3Engine.SwitchPlan(); sp.id = id7
    hub.receive(id: id7, event: .switchPlan(sp))
    let (rg, rh) = await (g, h)
    expect(rg == .success(.state("failed", reason: "checksum")) && rh == .success(.switchPlan(sp)), "SX3 IntP: the switch ended failed, the plan answered")

    // the worker's exit ends every wait; a duplicate id and a one-way op are refused
    let id5 = hub.newID()
    async let e = intpResult(hub, .uploadPending(id: id5, project: "srv-1", workspace: "/s/w"), timeout: nil)
    _ = await intpWait(5) { hub.waitingCount == 1 }
    let dup = await intpResult(hub, .uploadPending(id: id5, project: "srv-1", workspace: "/s/w"), timeout: 1)
    expect(dup == .failure(.duplicateID), "SX3 IntP: an id already waiting is refused")
    hub.exited()
    let re = await e
    expect(re == .failure(.exited) && hub.waitingCount == 0, "SX3 IntP: the worker's exit ends every wait")
    let oneWay = await intpResult(hub, .fetched(id: hub.newID(), ref: "a", path: "/tmp/a"), timeout: 1)
    let v1 = await intpResult(hub, .stop, timeout: 1)
    expect(oneWay == .failure(.noAnswer) && v1 == .failure(.noAnswer), "SX3 IntP: an op with no answering event is not waited for")
    let down = SX3Hub(send: { _ in false }, mode: intpPorts(IntPLog<String>(), store: store))
    let nr = await intpResult(down, .deletePlan(id: down.newID(), project: "srv-1", root: "/p"), timeout: 5)
    expect(nr == .failure(.notRunning) && down.waitingCount == 0, "SX3 IntP: no worker, the op fails at once")
}

/// A request with no answer times out once; a late answer changes nothing.
func sx3IntPTimeout() async {
    let hub = SX3Hub(idPrefix: "to", send: { _ in true }, mode: intpPorts(IntPLog<String>(), store: NSMutableDictionary()))
    let id = hub.newID()
    let started = Date()
    let r = await intpResult(hub, .deletePlan(id: id, project: "srv-1", root: "/p"), timeout: 0.3)
    let took = Date().timeIntervalSince(started)
    expect(r == .failure(.timeout) && took >= 0.25 && took < 5, "SX3 IntP: a request with no answer times out (\(took) s)")
    var dp = SX3Engine.DeletePlan(); dp.id = id
    hub.receive(id: id, event: .deletePlan(dp))
    expect(hub.waitingCount == 0, "SX3 IntP: a late answer after the timeout changes nothing")
    // an answer before the timeout wins and the timer then changes nothing
    let id2 = hub.newID()
    async let f = intpResult(hub, .deletePlan(id: id2, project: "srv-1", root: "/p"), timeout: 0.3)
    _ = await intpWait(5) { hub.waitingCount == 1 }
    dp.id = id2
    hub.receive(id: id2, event: .deletePlan(dp))
    let rf = await f
    try? await Task.sleep(nanoseconds: 400_000_000)
    expect(rf == .success(.deletePlan(dp)) && hub.waitingCount == 0, "SX3 IntP: an answer before the timeout is the result")
}

/// D4: a mode event is acked with the value read back from the (fake) registry; never left unanswered.
func sx3IntPModeAck() async {
    let calls = IntPLog<String>()
    let store = NSMutableDictionary(dictionary: ["orbit": "local"])
    let ports = intpPorts(calls, store: store)
    let ok = await SX3Hub.modeAck(project: "srv-1", mode: "m2", ports: ports)
    expect(ok == .modeAck(project: "srv-1", mode: "m2", ok: true) && store["orbit"] as? String == "server",
           "SX3 IntP: the mode is written to the registry and acked with the value read")
    expect(calls.all == ["write orbit m2", "read orbit"], "SX3 IntP: write first, then the read-back (\(calls.all))")
    let unknown = await SX3Hub.modeAck(project: "srv-404", mode: "m3", ports: ports)
    expect(unknown == .modeAck(project: "srv-404", mode: "m3", ok: false), "SX3 IntP: an unknown project is acked ok false")
    let word = await SX3Hub.modeAck(project: "srv-1", mode: "cloud", ports: ports)
    expect(word == .modeAck(project: "srv-1", mode: "m2", ok: false) && store["orbit"] as? String == "server",
           "SX3 IntP: an unknown word writes nothing and is acked ok false with the mode on disk")
    let lost = await SX3Hub.modeAck(project: "srv-1", mode: "m3", ports: intpPorts(IntPLog<String>(), store: store, readOverride: .some(.server)))
    expect(lost == .modeAck(project: "srv-1", mode: "m2", ok: false), "SX3 IntP: a read-back that differs is acked ok false with what was read")
    let unread = await SX3Hub.modeAck(project: "srv-1", mode: "m3", ports: intpPorts(IntPLog<String>(), store: store, readOverride: .some(nil)))
    expect(unread == .modeAck(project: "srv-1", mode: "m3", ok: false), "SX3 IntP: a registry that cannot be read is acked ok false")
    let gone = NSMutableDictionary()
    let missing = await SX3Hub.modeAck(project: "srv-1", mode: "m2", ports: intpPorts(IntPLog<String>(), store: gone))
    expect(missing == .modeAck(project: "srv-1", mode: "m2", ok: false), "SX3 IntP: a project not in the registry is acked ok false")

    // through the hub: the event is passed on and the ack goes to the worker by itself
    let sent = IntPLog<SX3Engine.Command>(), updates = IntPLog<SX3Engine.Event>()
    store["orbit"] = "server"
    let hub = SX3Hub(send: { sent.add($0); return true }, mode: ports, onUpdate: { updates.add($0) })
    hub.receive(id: nil, event: .mode(project: "srv-1", mode: "m3"))
    let acked = await intpWait(5) { sent.all.contains(.modeAck(project: "srv-1", mode: "m3", ok: true)) }
    expect(acked && store["orbit"] as? String == "server_copy", "SX3 IntP: the hub acks a mode event with the registry's new value")
    expect(updates.all.contains(.mode(project: "srv-1", mode: "m3")), "SX3 IntP: the mode event is passed on to the screens")
}

/// D5: the server project id is registered once per project and found both ways; a sign-out clears it.
func sx3IntPProjectIDs() async {
    let ids = SX3ProjectIDs()
    var registrations = 0
    let first = try? await ids.resolve(slug: "orbit") { registrations += 1; return "srv-1" }
    let again = try? await ids.resolve(slug: "orbit") { registrations += 1; return "srv-other" }
    expect(first == "srv-1" && again == "srv-1" && registrations == 1, "SX3 IntP: one registration per project, then the cache")
    expect(ids.id(slug: "orbit") == "srv-1" && ids.slug(id: "srv-1") == "orbit" && ids.slug(id: "srv-2") == nil, "SX3 IntP: the id both ways")
    struct Down: Error {}
    let failed = try? await ids.resolve(slug: "beta") { throw Down() }
    expect(failed == nil && ids.id(slug: "beta") == nil, "SX3 IntP: a failed registration caches nothing")
    ids.remember(slug: "orbit-renamed", id: "srv-1")
    expect(ids.slug(id: "srv-1") == "orbit-renamed" && ids.id(slug: "orbit") == nil, "SX3 IntP: one slug per server id")
    ids.remember(slug: "", id: "srv-3"); ids.remember(slug: "gamma", id: "")
    expect(ids.slug(id: "srv-3") == nil && ids.id(slug: "gamma") == nil, "SX3 IntP: an empty slug or id is not kept")
    ids.clear()
    expect(ids.id(slug: "orbit-renamed") == nil, "SX3 IntP: clear forgets every id")
}

private let intpWorkerScript = #"""
out="$1"
IFS= read -r hello
echo '{"event":"ready","v":1}'
IFS= read -r op
printf '%s\n' "$op" > "$out/op"
id=$(printf '%s' "$op" | sed -n 's/.*"id":"\([^"]*\)".*/\1/p')
echo '{"event":"progress","id":"'"$id"'","files_done":1,"files_total":2,"bytes_done":5,"bytes_total":10}'
echo '{"event":"dry_run","id":"'"$id"'","files":2,"bytes":10,"recording_bytes":4,"excluded":[],"remove_files":2,"remove_bytes":10,"synced_folders":[]}'
echo '{"event":"mode","project":"srv-1","mode":"m2"}'
IFS= read -r ack
printf '%s\n' "$ack" > "$out/ack"
echo '{"event":"state","state":"done"}'
"""#

private final class IntPBox: @unchecked Sendable {
    var worker: SX3Worker?
    var hub: SX3Hub?
}

/// The whole path against a /bin/sh fake worker: the op goes over stdin with its id, the dry_run answer with that id
/// ends the request, the mode event gets the exact mode_ack line on the worker's stdin.
func sx3IntPFakeWorker() async {
    let fm = FileManager.default
    let dir = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("sx3-intp-\(UUID().uuidString)")
    try? fm.createDirectory(at: dir, withIntermediateDirectories: true)
    defer { try? fm.removeItem(at: dir) }
    let script = dir.appendingPathComponent("fake_worker.sh")
    try? Data(intpWorkerScript.utf8).write(to: script)
    func read(_ n: String) -> String { (try? String(contentsOf: dir.appendingPathComponent(n), encoding: .utf8)) ?? "" }

    let store = NSMutableDictionary(dictionary: ["orbit": "local"])
    let box = IntPBox(), updates = IntPLog<SX3Engine.Event>()
    let hub = SX3Hub(idPrefix: "fw", send: { c in
        guard let w = box.worker, w.running else { return false }
        w.send(c); return true
    }, mode: intpPorts(IntPLog<String>(), store: store), onUpdate: { updates.add($0) })
    let dedup = Data("TEST-ONLY-dedup-key-0123456789ab".utf8).base64EncodedString()
    let w = SX3Worker(spawn: SX3Engine.Spawn(executable: "/bin/sh", arguments: [script.path, dir.path], environment: ["PATH": "/usr/bin:/bin"]),
                      api: "https://api.example.com", dedupKey: dedup, token: { "TEST-ONLY-access-token-1" },
                      queue: DispatchQueue(label: "intp-fake"), log: { _ in }, onStatus: { _ in },
                      onEvent: { id, e in hub.receive(id: id, event: e) }, onExit: { _ in hub.exited() })
    box.worker = w; box.hub = hub
    defer { w.terminate() }
    do { try await w.start(flagOn: true) } catch { expect(false, "SX3 IntP: the fake worker starts (\(error))"); return }
    let id = hub.newID()
    let r = await intpResult(hub, .migrate(id: id, project: "srv-1", root: "/p/orbit", slug: "orbit", target: .server, dryRun: true, exclusions: nil),
                             timeout: 10)
    var dry = SX3Engine.DryRun(); dry.id = id; dry.files = 2; dry.bytes = 10; dry.recordingBytes = 4; dry.removeFiles = 2; dry.removeBytes = 10
    expect(r == .success(.dryRun(dry)), "SX3 IntP: the fake worker's dry_run with the op's id answers the request (\(r))")
    expect(read("op").contains(#""id":"\#(id)""#) && read("op").contains(#""op":"start""#) && read("op").contains(#""target":"m2""#),
           "SX3 IntP: the op reached the worker's stdin with its id")
    let acked = await intpWait(10) { !read("ack").isEmpty }
    expect(acked && read("ack") == #"{"mode":"m2","ok":true,"op":"mode_ack","project":"srv-1"}"# + "\n",
           "SX3 IntP: the worker got the exact mode_ack line (\(read("ack")))")
    expect(store["orbit"] as? String == "server", "SX3 IntP: the fake registry holds the mode the worker set")
    _ = await intpWait(10) { !w.running }
    _ = await intpWait(5) { updates.all.contains(.state("done", reason: nil)) }
    expect(updates.all.contains(.progress(.init(filesDone: 1, filesTotal: 2, bytesDone: 5, bytesTotal: 10)))
           && updates.all.contains(.mode(project: "srv-1", mode: "m2")) && updates.all.contains(.state("done", reason: nil)),
           "SX3 IntP: progress, mode and state reached the stream")
    expect(hub.waitingCount == 0, "SX3 IntP: nothing waits after the worker ended")
}

/// Section 5: every new text in EN and UK with the same placeholders and no em dash.
let sx3IntPKeys = [
    "storage.switch.window.title", "storage.switch.checking", "storage.migrate.done", "storage.migrate.failed", "storage.migrate.finishing",
    "storage.toLocal.progress", "storage.toLocal.verifying", "storage.toLocal.deleting", "storage.toLocal.done", "storage.switch.confirm",
    "storage.toCopy.progress", "storage.pending.now", "storage.pending.zero", "storage.delete.offer.title", "workspace.needsServer.offline",
    "storage.m3.restored.notice", "storage.overwritten.open",
]

func sx3IntPTexts() {
    let dir = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent().appendingPathComponent("Resources/i18n")
    func load(_ l: String) -> [String: String] {
        guard let d = try? Data(contentsOf: dir.appendingPathComponent("\(l).json")),
              let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any] else { return [:] }
        return o.compactMapValues { $0 as? String }
    }
    let en = load("en"), uk = load("uk")
    expect(!en.isEmpty && !uk.isEmpty, "SX3 IntP: en.json and uk.json load")
    func holes(_ s: String) -> Set<String> {
        var out = Set<String>(), cur: String?
        for ch in s { if ch == "{" { cur = "" } else if ch == "}" { if let c = cur { out.insert(c) }; cur = nil } else if cur != nil { cur!.append(ch) } }
        return out
    }
    expect(Set(sx3IntPKeys).count == 17, "SX3 IntP: the 17 keys of section 5")
    for k in sx3IntPKeys {
        let e = en[k] ?? "", u = uk[k] ?? ""
        expect(!e.isEmpty && !u.isEmpty, "SX3 IntP: \(k) in EN and UK")
        expect(holes(e) == holes(u), "SX3 IntP: \(k) has the same placeholders in EN and UK")
        expect(!e.contains("\u{2014}") && !u.contains("\u{2014}"), "SX3 IntP: \(k) has no em dash")
    }
    let want: [String: Set<String>] = ["storage.migrate.done": ["n"], "storage.migrate.failed": ["reason"], "storage.toLocal.progress": ["done", "n"],
                                       "storage.toCopy.progress": ["done", "n"], "storage.pending.now": ["n"], "storage.m3.restored.notice": ["file", "days"]]
    for (k, h) in want { expect(holes(en[k] ?? "") == h, "SX3 IntP: \(k) placeholders") }
    expect(en["storage.pending.zero"]?.hasSuffix("0") == true && en["storage.switch.window.title"] == "Where this project is kept",
           "SX3 IntP: the section 5 wording")
}

/// The app holder binds the hub to the real things (SX3Service is app code, so its source is pinned).
func sx3IntPSources() {
    let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    func src(_ f: String) -> String { (try? String(contentsOf: root.appendingPathComponent("LiveTips/\(f)"), encoding: .utf8)) ?? "" }
    let svc = src("SX3Service.swift"), sync = src("CallSyncService.swift")
    expect(svc.contains("@MainActor\nfinal class SX3Service: ObservableObject") && svc.contains("static let shared = SX3Service()"),
           "SX3 IntP: SX3Service is a main-actor singleton")
    expect(svc.contains("SX3Engine.dedupKey(store: SecretStore(service: BuildVariant.appBundleID))") && svc.contains("Task.detached"),
           "SX3 IntP: the dedup key is read off the main thread")
    expect(svc.contains("EvidenceEngine.plan(saved: saved, appRoot: appRoot, bundleEngine: bundleEngine")
           && svc.contains("SX3Engine.spawn(python: engine.sidecarPython, coreDir: engine.sidecarDir, support: support")
           && svc.contains("support = AppPaths.support.path"), "SX3 IntP: the engine as project memory resolves it, LT_SUPPORT_DIR = AppPaths.support")
    expect(svc.contains("try? await PacenoteAccount.shared.accessToken()") && svc.contains("guard flagOn else { throw SX3Worker.StartError.flagOff }")
           && svc.contains("guard PacenoteAccount.shared.signedIn else"), "SX3 IntP: the token of the session, only with the flag on and signed in")
    expect(svc.contains("SettingsWindow.model.registry.update(slug: slug) { $0.storageMode = mode }") && svc.contains("await MainActor.run")
           && svc.contains("ProjectRegistry.load(from: AppPaths.projects).project(slug: slug)?.storageMode"),
           "SX3 IntP: the mode is written through the registry on the main actor and read back from projects.json")
    if let r = svc.range(of: "read: { slug in") {
        expect(String(svc[r.upperBound...].prefix(120)).contains("Task.detached"), "SX3 IntP: the read-back runs off the main thread")
    } else { expect(false, "SX3 IntP: the read-back port exists") }
    expect(svc.contains("if let conditions { w.update(conditions) }") && svc.contains("c.longRunning ? nil : 120"),
           "SX3 IntP: a new worker pauses at once during a call; a move has no default timeout")
    expect(svc.contains("gate.ended(spoke:") && svc.contains("gate.closed") && svc.contains("gate.reset()") && svc.contains("sx3.worker.gaveUp") && svc.contains("hub.exited()"),
           "SX3 IntP: restarts after an unexpected exit go through SX3RestartGate (PB-348)")
    expect(svc.contains("SX3ProjectIDs.shared.remember(slug: p.slug, id: id)") && svc.contains("CallSyncService.shared.projectID(p, orgID: bodyOrg, personal: bodyOrg.isEmpty)"),
           "SX3 IntP: the server project id goes through the call sync's registration, cached")
    expect(!svc.contains("print(") && !svc.contains("NSLog("), "SX3 IntP: the holder prints nothing")
    expect(sync.contains("\n    func projectID(_ p: Project, orgID: String, personal: Bool) async throws -> String {") && !sync.contains("private func projectID("),
           "SX3 IntP: the registration is callable from SX3Service")
}

/// PB-348: a worker that ends right after its start is restarted at most 3 times, the person is told once.
func sx3IntPRestartGate() {
    var g = SX3RestartGate()
    expect(!g.closed, "PB-348: a new gate is open")
    for i in 1...3 { expect(g.ended(spoke: false) == .restart && !g.closed, "PB-348: early end \(i) is restarted") }
    expect(g.ended(spoke: false) == .giveUp(notify: true) && g.closed, "PB-348: the 4th early end closes the gate with one notice")
    expect(g.ended(spoke: false) == .giveUp(notify: false) && g.closed, "PB-348: no second notice in the same streak")
    g.reset()
    expect(!g.closed && g.ended(spoke: false) == .restart, "PB-348: a reset (new session, Try again) opens the gate")
    var h = SX3RestartGate()
    _ = h.ended(spoke: false); _ = h.ended(spoke: false)
    expect(h.ended(spoke: true) == .restart && h.earlyEnds == 0, "PB-348: a worker that spoke clears the count")
    expect(h.ended(spoke: true) == .giveUp(notify: false) && !h.closed,
           "PB-348: a worker that spoke and ended again is not restarted at once (an op starts it), and the gate stays open")
    h.reset()
    for _ in 1...3 { _ = h.ended(spoke: false) }
    expect(h.ended(spoke: false) == .giveUp(notify: true), "PB-348: after a worker that spoke the next streak is told again")
    let svc = (try? String(contentsOfFile: URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .appendingPathComponent("LiveTips/SX3Service.swift").path, encoding: .utf8)) ?? ""
    expect(svc.contains("if gate.closed { throw"), "PB-348: ensureStarted spawns nothing while the gate is closed (the lazy op path)")
    // round 1: a retry closure without `action: .retry` gives a notice with no button, so the gate never reopened
    expect(svc.contains("post(L(\"sx3.worker.gaveUp\"), level: .warning, action: .retry, retry:") && svc.contains("self?.reopen()"),
           "PB-348: the gave-up notice has a Try again button that reopens the gate")
    let center = (try? String(contentsOfFile: URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .appendingPathComponent("LiveTips/NoticeCenter.swift").path, encoding: .utf8)) ?? ""
    expect(center.contains("action: action == .retry && retry == nil ? nil : action") && center.contains("case .retry: retry?()"),
           "PB-348: a notice's Try again runs its retry closure only when the action is .retry")
    expect(NoticeLevel.warning.autoDismissSeconds == nil, "PB-348: the gave-up warning stays until the person acts on it")
}
