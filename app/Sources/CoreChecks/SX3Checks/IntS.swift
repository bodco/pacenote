import Foundation
import LiveTipsCore

// PB-122 (SX3) integration block, pipeline PB-122-int-S (docs/specs/PB-122-int-integration.md section 4). Only this
// pipeline fills this stub; the runner in SX3Checks.swift already calls it.
// The switch window (LiveTips/StorageSwitchWindow.swift) is in the app target, which CoreChecks cannot import. So this
// file proves its three guards in two halves:
// 1. the same sequences the window runs, over the core types it uses (StorageSwitchFlow, StorageMigrationScreen) and a
//    scripted fake worker behind SX3Hub, the holder SX3Service wraps: a refused switch changes nothing and sends no
//    run, the mode changes only after the app's mode_ack wrote and read it back, a local delete is sent only for a
//    confirmed plan;
// 2. source checks that the window keeps exactly those guards, and that the project page, the picker and the
//    first-start list use the window (failing first: the window does not exist on the base).
// Only TEST-ONLY values: no Keychain, no network, no registry of the person.
func sx3CheckIntS() async {
    await sx3IntSRefusedSwitch()
    await sx3IntSModeAfterAck()
    await sx3IntSDeleteAfterConfirm()
    sx3IntSSources()
}

private final class IntSLog<T>: @unchecked Sendable {
    private let lock = NSLock()
    private var items: [T] = []
    func add(_ t: T) { lock.lock(); items.append(t); lock.unlock() }
    var all: [T] { lock.lock(); defer { lock.unlock() }; return items }
}

private func intsWait(_ seconds: Double, _ cond: () -> Bool) async -> Bool {
    let end = Date().addingTimeInterval(seconds)
    while Date() < end {
        if cond() { return true }
        try? await Task.sleep(nanoseconds: 20_000_000)
    }
    return cond()
}

/// The registry of the fake: slug to the stored mode name, written only by the mode_ack port.
private func intsPorts(_ store: NSMutableDictionary, writes: IntSLog<String>) -> SX3Hub.ModePorts {
    SX3Hub.ModePorts(slug: { id in id == "srv-orbit" ? "orbit" : nil },
                     write: { slug, m in
                         writes.add("\(slug) \(SX3Engine.wire(m))")
                         guard store[slug] != nil else { return false }
                         store[slug] = m.rawValue; return true
                     },
                     read: { slug in (store[slug] as? String).map { StorageMode.parse($0) } })
}

/// How the window reads an answer of a real move or a switch (StorageSwitchHost.outcome): the engine's words for
/// `StorageSwitchFlow.finish(status:reason:)`.
private func intsOutcome(_ r: Result<SX3Engine.Event, Error>) -> (status: String, reason: String?) {
    switch r {
    case .success(.state(let s, let reason)): return s == "done" ? ("done", nil) : ("failed", reason ?? s)
    case .success: return ("failed", "unexpected")
    case .failure(let e):
        if case .refused(let code, _)? = e as? SX3Hub.Failure { return (code == "busy" ? "busy" : "refused", code) }
        return ("failed", (e as? SX3Hub.Failure) == .exited ? "exited" : "error")
    }
}

private func intsRequest(_ hub: SX3Hub, _ c: SX3Engine.Command, timeout: Double? = 10) async -> Result<SX3Engine.Event, Error> {
    do { return .success(try await hub.request(c, timeout: timeout)) } catch { return .failure(error) }
}

private func intsIsRun(_ c: SX3Engine.Command) -> Bool {
    switch c {
    case .switchMode: return true
    case .migrate(_, _, _, _, _, let dry, _): return !dry
    default: return false
    }
}

/// A refused switch changes nothing: the flow refuses before any run is sent (another Mac has pending files, M1 is
/// forbidden, a plan has blockers), and an engine refusal of a sent switch leaves the mode, the registry and the phase.
func sx3IntSRefusedSwitch() async {
    let store = NSMutableDictionary(dictionary: ["orbit": "server"])
    let writes = IntSLog<String>(), sent = IntSLog<SX3Engine.Command>()
    let hub = SX3Hub(idPrefix: "s", send: { sent.add($0); return true }, mode: intsPorts(store, writes: writes))
    let plan = StorageSwitchPlan(count: 12, bytes: 4_000_000)

    // other_mac_pending true: the window builds a non-empty list without a name; the refusal is the general text
    var f = StorageSwitchFlow(project: "Orbit", facts: StorageSwitchFacts(current: .server, pendingElsewhere: [""], pendingHere: false, folder: .notSynced))
    let before = f
    expect(f.choose(.local, plan: plan) == .otherMacPending(""), "SX3 IntS: another Mac with pending files refuses M2 > M1")
    expect(f.mode == .server && f.phase == .choosing && f.target == nil && f.plan == nil && f.confirm() == nil,
           "SX3 IntS: the refused choice changed nothing and gives no run")
    expect(f.message == MigrationText("storage.switch.refused") && f.mode == before.mode, "SX3 IntS: an unnamed Mac reads as the general refusal")

    // the server did not answer GET /v1/projects/{id}/storage: unknown, refused (fail closed)
    var u = StorageSwitchFlow(project: "Orbit", facts: StorageSwitchFacts(current: .serverCopy, org: .unknown, pendingElsewhere: nil, pendingHere: nil, folder: .notSynced))
    expect(u.choose(.local, plan: plan) == .unknown && u.mode == .serverCopy && u.confirm() == nil, "SX3 IntS: no storage answer refuses M3 > M1")
    // allowed_modes without m1
    var o = StorageSwitchFlow(project: "Orbit", facts: StorageSwitchFacts(current: .server, org: .org(OrgStoragePolicy(["allow_local_only": false])),
                                                                         folder: .notSynced))
    expect(!o.targets.contains(.local) && o.choose(.local, plan: plan) == .orgForbidsLocal && o.mode == .server, "SX3 IntS: an organization without m1 refuses M1")
    // a plan with blockers: the window maps the first blocker and never chooses
    var b = StorageSwitchFlow(project: "Orbit", facts: StorageSwitchFacts(current: .server, folder: .notSynced))
    let blocked = StorageSwitchPlan(count: 3, bytes: 10, blockers: ["server_unreadable"])
    expect(b.choose(.serverCopy, plan: blocked) == .noPlan && b.phase == .choosing && b.confirm() == nil, "SX3 IntS: a blocked plan refuses")
    expect(StorageSwitchRefusal.engine("server_unreadable", facts: b.facts) == .noPlan && StorageSwitchRefusal.engine("brand_new", facts: b.facts).text
           == MigrationText("storage.switch.refused"), "SX3 IntS: blocker words map, an unknown one shows the general refusal")
    expect(sent.all.isEmpty, "SX3 IntS: nothing was sent for a refused choice")

    // a sent switch the engine refuses: mode, registry and phase as before
    var r = StorageSwitchFlow(project: "Orbit", facts: StorageSwitchFacts(current: .server, folder: .notSynced))
    expect(r.choose(.serverCopy, plan: plan) == nil, "SX3 IntS: M2 > M3 is offered")
    guard let kind = r.confirm() else { expect(false, "SX3 IntS: confirm gives the switch"); return }
    let id = hub.newID(), from = r.mode
    async let answer = intsRequest(hub, .switchMode(id: id, project: "srv-orbit", root: "/p/orbit", from: from, to: kind.target, planID: "pl-1"), timeout: nil)
    _ = await intsWait(5) { hub.waitingCount == 1 }
    hub.receive(id: id, event: .error(code: "pending_here", message: "files wait"))
    let out = intsOutcome(await answer)
    let now = (store["orbit"] as? String).map { StorageMode.parse($0) } ?? r.mode
    r.finish(status: out.status, reason: out.reason, modeNow: now)
    expect(out.status == "refused" && r.mode == .server && r.phase == .choosing && r.refusal == .pendingHere,
           "SX3 IntS: an engine refusal changes nothing, its reason is shown")
    expect(writes.all.isEmpty && store["orbit"] as? String == "server", "SX3 IntS: a refused switch wrote no mode")
    var busy = StorageSwitchFlow(project: "Orbit", facts: StorageSwitchFacts(current: .server, folder: .notSynced))
    _ = busy.choose(.serverCopy, plan: plan); _ = busy.confirm()
    let bo = intsOutcome(.failure(SX3Hub.Failure.refused(code: "busy", message: "")))
    busy.finish(status: bo.status, reason: bo.reason, modeNow: .server)
    expect(bo.status == "busy" && busy.refusal == .busy && busy.mode == .server, "SX3 IntS: a busy engine changes nothing")
}

/// The mode changes only after mode_ack: the worker's `mode` event makes the app write and read the registry, and the
/// flow takes the mode it read. A `done` without the ack (or a failed run) leaves the old mode.
func sx3IntSModeAfterAck() async {
    let store = NSMutableDictionary(dictionary: ["orbit": "server"])
    let writes = IntSLog<String>(), sent = IntSLog<SX3Engine.Command>()
    let hubRef = IntSLog<SX3Hub>()
    // the fake worker: a switch emits mode first, and `done` only once the app's ack came back
    let hub = SX3Hub(idPrefix: "m", send: { c in
        sent.add(c)
        guard let h = hubRef.all.first else { return true }
        switch c {
        case .switchMode(_, let p, _, _, let to, _):
            let wire = SX3Engine.wire(to)     // a String: StorageMode itself is not Sendable
            DispatchQueue.global().asyncAfter(deadline: .now() + 0.05) {
                h.receive(id: nil, event: .progress(.init(filesDone: 6, filesTotal: 12)))
                h.receive(id: nil, event: .mode(project: p, mode: wire))
            }
        case .modeAck(_, let m, let ok):
            if let run = sent.all.reversed().first(where: intsIsRun), let rid = run.id {
                DispatchQueue.global().asyncAfter(deadline: .now() + 0.05) {
                    h.receive(id: rid, event: .state(ok ? "done" : "failed", reason: ok ? nil : "mode_not_set:\(m)"))
                }
            }
        default: break
        }
        return true
    }, mode: intsPorts(store, writes: writes))
    hubRef.add(hub)

    var f = StorageSwitchFlow(project: "Orbit", facts: StorageSwitchFacts(current: .server, folder: .notSynced))
    _ = f.choose(.serverCopy, plan: StorageSwitchPlan(count: 12, bytes: 4_000_000))
    guard let kind = f.confirm() else { expect(false, "SX3 IntS: confirm gives the switch"); return }
    expect(f.mode == .server && store["orbit"] as? String == "server", "SX3 IntS: confirming changes no mode")
    let id = hub.newID()
    let answer = await intsRequest(hub, .switchMode(id: id, project: "srv-orbit", root: "/p/orbit", from: f.mode, to: kind.target, planID: "pl-1"), timeout: 10)
    let acks = sent.all.compactMap { c -> (String, Bool)? in if case let .modeAck(_, m, ok) = c { return (m, ok) }; return nil }
    expect(acks.count == 1 && acks[0].0 == "m3" && acks[0].1, "SX3 IntS: the app acked the mode it read back")
    expect(writes.all == ["orbit m3"], "SX3 IntS: the registry was written once, by the ack")
    expect(f.mode == .server, "SX3 IntS: the flow keeps the old mode while the run goes")
    let out = intsOutcome(answer)
    let now = (store["orbit"] as? String).map { StorageMode.parse($0) } ?? f.mode     // the window reads projects.json back
    f.finish(status: out.status, reason: out.reason, modeNow: now)
    expect(out.status == "done" && f.mode == .serverCopy && f.phase == .done(.copyFromServer), "SX3 IntS: the mode is the one read after the ack")

    // a worker that says done without a mode event: nothing was acked, the registry is unchanged, the flow says interrupted
    let store2 = NSMutableDictionary(dictionary: ["orbit": "server"])
    let writes2 = IntSLog<String>()
    let hub2Ref = IntSLog<SX3Hub>()
    let hub2 = SX3Hub(idPrefix: "n", send: { c in
        if case .switchMode(let id, _, _, _, _, _) = c, let h = hub2Ref.all.first {
            DispatchQueue.global().asyncAfter(deadline: .now() + 0.05) { h.receive(id: id, event: .state("done", reason: nil)) }
        }
        return true
    }, mode: intsPorts(store2, writes: writes2))
    hub2Ref.add(hub2)
    var g = StorageSwitchFlow(project: "Orbit", facts: StorageSwitchFacts(current: .server, folder: .notSynced))
    _ = g.choose(.serverCopy, plan: StorageSwitchPlan(count: 1, bytes: 1))
    guard let k2 = g.confirm() else { expect(false, "SX3 IntS: confirm gives the switch"); return }
    let a2 = await intsRequest(hub2, .switchMode(id: hub2.newID(), project: "srv-orbit", root: "/p/orbit", from: g.mode, to: k2.target, planID: "pl"), timeout: 10)
    let o2 = intsOutcome(a2)
    g.finish(status: o2.status, reason: o2.reason, modeNow: (store2["orbit"] as? String).map { StorageMode.parse($0) } ?? g.mode)
    expect(g.mode == .server && writes2.all.isEmpty && g.canContinue, "SX3 IntS: done without mode_ack is not a switch (mode never guessed)")
    // the worker exits mid-run: failed, the mode read back is the old one
    var x = StorageSwitchFlow(project: "Orbit", facts: StorageSwitchFacts(current: .server, folder: .notSynced))
    _ = x.choose(.serverCopy, plan: StorageSwitchPlan(count: 1, bytes: 1)); _ = x.confirm()
    let ox = intsOutcome(.failure(SX3Hub.Failure.exited))
    x.finish(status: ox.status, reason: ox.reason, modeNow: .server)
    expect(ox.status == "failed" && x.mode == .server && x.message == MigrationText("storage.switch.interrupted"), "SX3 IntS: an exit leaves the old mode")
}

/// M1 > M2: the dry run feeds the screen, the real run goes only after confirm, and delete_apply only for an offer the
/// person confirmed, with that offer's plan id. Never in a synced or unknown folder, never with blockers, never in M3.
func sx3IntSDeleteAfterConfirm() async {
    let sent = IntSLog<SX3Engine.Command>()
    let hubRef = IntSLog<SX3Hub>()
    let hub = SX3Hub(idPrefix: "d", send: { c in
        sent.add(c)
        guard let h = hubRef.all.first, let id = c.id else { return true }
        let step: String     // a Sendable tag: the command enum itself is not Sendable
        switch c {
        case .migrate(_, _, _, _, _, true, _): step = "dry"
        case .migrate(_, _, _, _, _, false, _): step = "run"
        case .deletePlan: step = "plan"
        case .deleteApply: step = "apply"
        default: step = ""
        }
        DispatchQueue.global().asyncAfter(deadline: .now() + 0.02) {
            switch step {
            case "dry":
                var d = SX3Engine.DryRun(); d.id = id; d.files = 80; d.bytes = 2_400_000_000; d.recordingBytes = 2_000_000_000
                d.removeFiles = 70; d.removeBytes = 2_200_000_000
                h.receive(id: id, event: .dryRun(d))
            case "run": h.receive(id: id, event: .state("done", reason: nil))
            case "plan":
                var p = SX3Engine.DeletePlan(); p.id = id; p.planID = "plan-7"; p.files = 70; p.bytes = 2_200_000_000
                h.receive(id: id, event: .deletePlan(p))
            case "apply":
                var d = SX3Engine.Deleted(); d.id = id; d.files = 70; d.bytes = 2_200_000_000
                h.receive(id: id, event: .deleted(d))
            default: break
            }
        }
        return true
    }, mode: intsPorts(NSMutableDictionary(dictionary: ["orbit": "local"]), writes: IntSLog<String>()))
    hubRef.add(hub)

    var f = StorageSwitchFlow(project: "Orbit", facts: StorageSwitchFacts(current: .local, folder: .notSynced))
    expect(f.choose(.server, plan: nil) == nil && f.kind == .toServer, "SX3 IntS: M1 > M2 uses the migration screen")
    guard case .success(.dryRun(let d)) = await intsRequest(hub, .migrate(id: hub.newID(), project: "srv-orbit", root: "/p/orbit", slug: "orbit",
                                                                          target: .server, dryRun: true, exclusions: .defaults)) else {
        expect(false, "SX3 IntS: the dry run answers"); return
    }
    let dry = MigrationDryRun(files: d.files, bytes: d.bytes, recordingBytes: d.recordingBytes, removeFiles: d.removeFiles, removeBytes: d.removeBytes)
    guard var screen = f.migrationScreen(dryRun: dry) else { expect(false, "SX3 IntS: the flow gives the screen"); return }
    expect(screen.canStart && screen.dryRun.files == 80 && screen.removeAfter != nil, "SX3 IntS: the screen shows the real dry run counts")
    expect(!sent.all.contains(where: intsIsRun), "SX3 IntS: the dry run sent no real run")
    guard f.confirm() == .toServer else { expect(false, "SX3 IntS: Move this project confirms"); return }
    let run = await intsRequest(hub, .migrate(id: hub.newID(), project: "srv-orbit", root: "/p/orbit", slug: "orbit", target: .server, dryRun: false, exclusions: .defaults), timeout: nil)
    f.finish(status: intsOutcome(run).status, reason: nil, modeNow: .server)
    screen.phase = .done
    expect(f.phase == .done(.toServer), "SX3 IntS: the move is done once the mode read back is M2")
    expect(!sent.all.contains { if case .deleteApply = $0 { return true }; return false }, "SX3 IntS: nothing deleted before the plan")
    guard case .success(.deletePlan(let p)) = await intsRequest(hub, .deletePlan(id: hub.newID(), project: "srv-orbit", root: "/p/orbit")) else {
        expect(false, "SX3 IntS: the delete plan answers"); return
    }
    let plan = MigrationDeletePlan(confirmCount: p.files, confirmBytes: p.bytes, planId: p.planID, blockers: p.blockers)
    // the offers that never exist
    expect(screen.deleteOffer(MigrationDeletePlan(confirmCount: 70, confirmBytes: 1, planId: "plan-7", blockers: ["pending_backup"])) == nil,
           "SX3 IntS: a plan with blockers offers no delete")
    for v in [CloudFolder.Verdict.unknown, .synced(.googleDrive)] {
        var s = screen; s.folder = v
        expect(s.deleteOffer(plan) == nil, "SX3 IntS: no delete offer in a \(v) folder")
    }
    var m3 = screen; m3.target = .serverCopy
    expect(m3.deleteOffer(plan) == nil && screen.deleteOffer(MigrationDeletePlan(confirmCount: 70, confirmBytes: 1, planId: "")) == nil,
           "SX3 IntS: no delete offer in M3 or without a plan id")
    guard let offer = screen.deleteOffer(plan) else { expect(false, "SX3 IntS: a plain M2 folder offers the delete"); return }
    expect(offer.planId == "plan-7" && offer.count == 70, "SX3 IntS: the offer carries the plan and its count")
    // Keep: nothing sent
    expect(!sent.all.contains { if case .deleteApply = $0 { return true }; return false }, "SX3 IntS: Keep sends no delete")
    // Continue: delete_apply with the offer's plan id
    guard case .success(.deleted(let gone)) = await intsRequest(hub, .deleteApply(id: hub.newID(), project: "srv-orbit", root: "/p/orbit", planID: offer.planId)) else {
        expect(false, "SX3 IntS: delete_apply answers"); return
    }
    let applies = sent.all.compactMap { c -> String? in if case let .deleteApply(_, _, _, pl) = c { return pl }; return nil }
    expect(applies == ["plan-7"] && gone.files == 70, "SX3 IntS: one delete_apply, with the confirmed plan id")
}

/// The window keeps the guards above, and the page, the picker and the first-start list use it.
func sx3IntSSources() {
    let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    func src(_ f: String) -> String { (try? String(contentsOf: root.appendingPathComponent("LiveTips/\(f)"), encoding: .utf8)) ?? "" }
    let win = src("StorageSwitchWindow.swift"), page = src("ProjectStoragePageView.swift"), first = src("StorageFirstRunView.swift")
    let mig = src("StorageMigrationView.swift")
    expect(!win.isEmpty, "SX3 IntS: the switch window exists")
    func count(_ s: String, _ n: String) -> Int { s.components(separatedBy: n).count - 1 }
    // one window per project; reopening shows the same run (the pattern of DeleteCallPanel)
    expect(win.contains("final class StorageSwitchHost: ObservableObject") && win.contains("static var hosts: [String: StorageSwitchHost] = [:]")
           && win.contains("static var windows: [String: NSWindow] = [:]") && win.contains("if let w = windows[p.slug]"),
           "SX3 IntS: one host and one window per project, reopening shows the same run")
    expect(win.contains("static var running: String?") && win.contains("StorageSwitchRefusal.busy.text"), "SX3 IntS: one move or switch at a time")
    // the facts
    expect(win.contains("SX3Service.shared.serverProjectID(for: p)") && win.contains("PacenoteAccount.shared.api(\"GET\", \"/v1/projects/\\(")
           && win.contains("/storage\")") && win.contains("\"other_mac_pending\"") && win.contains("\"allowed_modes\""),
           "SX3 IntS: the facts come from GET /v1/projects/{id}/storage with the resolved server id")
    expect(win.contains("Task.detached(priority: .utility)") && win.contains("CloudFolder.live(folder: p.root)")
           && win.contains("WorkspaceService.entries(root:") && win.contains("WorkspaceService.projectID(p)"),
           "SX3 IntS: the folder verdict and pending files are read off the main thread")
    // guard 1: a real run only after confirm
    expect(count(win, "guard var f = flow, let kind = f.confirm() else") == 2 && count(win, "dryRun: false") == 1 && count(win, ".switchMode(") == 1,
           "SX3 IntS: the real move and the switch are sent only after the flow confirmed")
    expect(win.contains("f.choose(target, plan: plan)") && win.contains("f.choose(target, plan: nil)") && win.contains(".switchPlan(id:"),
           "SX3 IntS: the switch plan comes before the choice; the migration kinds use the dry run")
    // guard 2: the mode only from projects.json after the run
    expect(win.contains("let now = await StorageSwitchWindow.readMode(") && win.contains("f.finish(status: r.status, reason: r.reason, modeNow: now ?? f.mode)")
           && win.contains("ProjectRegistry.load(from: AppPaths.projects)") && !win.contains("finish(status: r.status, reason: r.reason, modeNow: target"),
           "SX3 IntS: the flow takes the mode read back from projects.json, never the target")
    // guard 3: delete_apply only inside the confirm of a built offer, with its plan id
    expect(count(win, ".deleteApply(") == 1 && win.contains("func confirmDelete(_ planID: String)")
           && win.contains("guard case .deleteOffer(_, let offer) = stage, offer.planId == planID") && win.contains("screen.deleteOffer(plan)"),
           "SX3 IntS: the local delete only for the confirmed plan")
    // progress, pauses, Drive
    // PB-279: the pauses (call, battery, network) are fed by SX3Service for the worker's whole life; the window only refreshes them
    expect(win.contains("SX3Service.shared.updates") && win.contains("SX3Service.shared.refreshConditions()")
           && win.contains("SX3Service.shared.send(.resume)"), "SX3 IntS: progress from events, the pauses from SX3Service, Resume")
    expect(win.contains("SX3Service.shared.$status") && win.contains("DriveRecordings.shared.fetchForMigration(") && win.contains(".fetched(id: runID"),
           "SX3 IntS: needs_fetch goes to the Drive client and is answered with fetched")
    // texts of section 5 this row shows
    for k in ["storage.switch.window.title", "storage.switch.checking", "storage.migrate.done", "storage.migrate.failed", "storage.migrate.finishing",
              "storage.toLocal.progress", "storage.toLocal.verifying", "storage.toLocal.deleting", "storage.toLocal.done", "storage.switch.confirm",
              "storage.toCopy.progress"] {
        expect(win.contains("\"\(k)\""), "SX3 IntS: the window shows \(k)")
    }
    expect(mig.contains("\"storage.delete.offer.title\""), "SX3 IntS: the delete confirmation has its title")
    // the request is cleared, the page and the picker follow the real mode
    // PB-331: the request is cleared for the account signed in, through the service that keys it per account
    expect(win.contains("StorageServerSyncService.setRequest(slug, nil)") && win.contains("NotificationCenter.default.post(name: StorageSwitchWindow.changed"),
           "SX3 IntS: the request is cleared and the page told the real mode")
    expect(page.contains("StorageSwitchWindow.open(project: p, target: m)") && page.contains("StorageSwitchWindow.changed"),
           "SX3 IntS: a mode choice opens the switch window and the page follows the result")
    // the first-start list, one project at a time, each confirmed in the window
    // PB-372: the list opens only when asked (see PB372.swift), and each project is still moved in its own window
    expect(first.contains("StorageSwitchWindow.openMoveList()") && !first.contains("nextFirstRunMove")
           && win.contains("stringArray(forKey: StorageFirstRunWindow.pendingMoveKey)"), "SX3 IntS: the first-start list is read and moved one by one")
    // no secret, no file work on the main thread in the views
    expect(!win.contains("accessToken") && !win.contains("Bearer") && !win.contains("dedup"), "SX3 IntS: the window handles no secret")
    expect(!win.contains("\u{2014}") && !page.contains("\u{2014}") && !first.contains("\u{2014}") && !mig.contains("\u{2014}"), "SX3 IntS: no em dash")
}
