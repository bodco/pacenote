import Foundation
import LiveTipsCore

// PB-122 (SX3): the CoreChecks of app-T9 switch flows (spec 1A.3; breakdown 2.5, 3.1). Failing first: a refused switch
// changes nothing (mode, phase, target, plan stay; no engine run is handed out). Pure model: nothing reads this Mac.
func sx3CheckT9() async {
    sx3T9RefusedChangesNothing()
    sx3T9EngineRefusalChangesNothing()
    sx3T9Kinds()
    sx3T9Confirmations()
    sx3T9ToLocalExpired()
    sx3T9KeptOnAnotherMac()
    sx3T9EngineAnswers()
}

private let t9Mike = "Mike's MacBook Air"
private let t9Emily = "Emily's iMac"
private let t9Plan = StorageSwitchPlan(count: 140, bytes: 3_200_000_000, expired: ["video/2026-08-01-intro.mp4", "video/2026-08-04-review.mp4"])

private func t9Facts(_ mode: StorageMode, org: StorageSwitchOrg = .personal, elsewhere: [String]? = [], here: Bool? = false,
                     kept: String? = nil, folder: CloudFolder.Verdict = .notSynced) -> StorageSwitchFacts {
    StorageSwitchFacts(current: mode, keptOnMac: kept, org: org, pendingElsewhere: elsewhere, pendingHere: here, folder: folder)
}

private func t9Org(allowLocal: Bool) -> StorageSwitchOrg {
    var p = OrgStoragePolicy(); p.allowLocalOnly = allowLocal; return .org(p)
}

/// The row's failing-first check: every refusal leaves the flow as it was, at the choice, at the confirmation and on resume.
func sx3T9RefusedChangesNothing() {
    let cases: [(String, StorageSwitchFacts, StorageMode, StorageSwitchPlan?, StorageSwitchRefusal)] = [
        ("org forbids M1", t9Facts(.server, org: t9Org(allowLocal: false)), .local, t9Plan, .orgForbidsLocal),
        ("org policy unknown", t9Facts(.serverCopy, org: .unknown), .local, t9Plan, .unknown),
        ("another Mac pending", t9Facts(.server, elsewhere: [t9Emily]), .local, t9Plan, .otherMacPending(t9Emily)),
        ("another Mac pending, no name", t9Facts(.server, elsewhere: [" "]), .local, t9Plan, .otherMacPending("")),
        ("pending elsewhere unknown", t9Facts(.server, elsewhere: nil), .local, t9Plan, .unknown),
        ("pending here", t9Facts(.serverCopy, here: true), .local, t9Plan, .pendingHere),
        ("pending here unknown", t9Facts(.serverCopy, here: nil), .local, t9Plan, .unknown),
        ("pending here, a copy from the server", t9Facts(.server, here: true), .serverCopy, t9Plan, .pendingHere),
        ("no plan", t9Facts(.server), .serverCopy, nil, .noPlan),
        ("plan blocked", t9Facts(.server), .local, StorageSwitchPlan(count: 0, bytes: 0, blockers: ["server_unreadable"]), .noPlan),
        ("same mode", t9Facts(.serverCopy), .serverCopy, t9Plan, .sameMode),
        ("kept on another Mac", t9Facts(.local, kept: t9Mike), .server, nil, .keptOnAnotherMac(t9Mike)),
    ]
    for (name, facts, to, plan, want) in cases {
        var f = StorageSwitchFlow(project: "Orbit", facts: facts)
        let before = (f.mode, f.phase, f.target, f.plan)
        let got = f.choose(to, plan: plan)
        expect(got == want && f.refusal == want, "SX3 T9: \(name) is refused as \(want), got \(String(describing: got))")
        expect(f.mode == before.0 && f.phase == before.1 && f.target == before.2 && f.plan == before.3,
               "SX3 T9: \(name) changes nothing (mode \(f.mode), phase \(f.phase))")
        expect(f.confirm() == nil && f.kind == nil && !f.canConfirm && f.confirmation == nil,
               "SX3 T9: \(name) hands out no engine run and no confirmation")
        expect(f.message == want.text, "SX3 T9: \(name) shows \(want.text.key)")
    }
    // a refusal word keeps "Nothing was changed" (generic) unless it has its own text
    expect(StorageSwitchRefusal.orgForbidsLocal.text.key == "storage.orgNoLocal", "SX3 T9: org refusal text")
    expect(StorageSwitchRefusal.otherMacPending(t9Emily).text == MigrationText("storage.switch.refused.otherMac", ["mac": t9Emily]),
           "SX3 T9: the other Mac is named")
    expect(StorageSwitchRefusal.otherMacPending("").text.key == "storage.switch.refused", "SX3 T9: no empty Mac name in a text")
    expect(StorageSwitchRefusal.pendingHere.text.key == "storage.switch.refused.pendingHere", "SX3 T9: the waiting files are said")
    for r in [StorageSwitchRefusal.unknown, .noPlan, .busy, .sameMode, .engine("bad_mode")] {
        expect(r.text.key == "storage.switch.refused", "SX3 T9: \(r) reads as a plain refusal")
    }

    // the facts change while the confirmation is open: confirm refuses and the confirmation stays as it was
    var f = StorageSwitchFlow(project: "Orbit", facts: t9Facts(.serverCopy))
    expect(f.choose(.local, plan: t9Plan) == nil, "SX3 T9: M3 > M1 may start")
    f.facts.pendingElsewhere = [t9Emily]
    let shown = f.phase
    expect(f.confirm() == nil && f.phase == shown && f.mode == .serverCopy && f.target == .local,
           "SX3 T9: confirm refused after another Mac got pending files changes nothing")
    expect(f.message?.key == "storage.switch.refused.otherMac", "SX3 T9: the refusal at confirm is said")

    // resume of an interrupted M1 switch is refused when the organization now forbids M1
    f.facts.pendingElsewhere = []
    expect(f.confirm() == .toLocal, "SX3 T9: confirm after the other Mac finished starts M3 > M1")
    f.finish(status: "incomplete", reason: "download_failed", modeNow: .serverCopy)
    f.facts.org = t9Org(allowLocal: false)
    let stopped = f.phase
    expect(f.resume() == nil && f.phase == stopped && f.mode == .serverCopy && f.refusal == .orgForbidsLocal,
           "SX3 T9: a refused resume changes nothing")
}

/// An engine refusal (status `refused` or `busy`) never changes the mode, whatever word it carries.
func sx3T9EngineRefusalChangesNothing() {
    let words: [(String, String?, StorageSwitchRefusal)] = [
        ("refused", "org_forbids_m1", .orgForbidsLocal), ("refused", "other_mac_pending", .otherMacPending(t9Emily)),
        ("refused", "pending_here", .pendingHere), ("refused", "pending_unknown", .unknown),
        ("refused", "org_policy_unknown", .unknown), ("refused", "already_m1", .engine("already_m1")),
        ("refused", "not_m2", .engine("not_m2")), ("refused", "something_new", .engine("something_new")),
        ("refused", nil, .engine("")), ("busy", nil, .busy),
    ]
    for (status, word, want) in words {
        var f = StorageSwitchFlow(project: "Orbit", facts: t9Facts(.server))
        _ = f.choose(.local, plan: t9Plan)
        expect(f.confirm() == .toLocal, "SX3 T9: M2 > M1 runs")
        f.facts.pendingElsewhere = [t9Emily]
        f.finish(status: status, reason: word, modeNow: .server)
        expect(f.mode == .server && f.phase == .choosing && f.target == nil && f.refusal == want,
               "SX3 T9: engine \(status) \(word ?? "nil") keeps M2, got \(f.mode) \(f.phase) \(String(describing: f.refusal))")
        expect(!f.canContinue, "SX3 T9: a refusal offers no Continue")
    }
}

/// Which switch each pair is, and which targets are offered.
func sx3T9Kinds() {
    let pairs: [(StorageMode, StorageMode, StorageSwitchKind?)] = [
        (.local, .server, .toServer), (.local, .serverCopy, .toCopy), (.server, .serverCopy, .copyFromServer),
        (.serverCopy, .server, .serverFromCopy), (.server, .local, .toLocal), (.serverCopy, .local, .toLocal),
        (.local, .local, nil), (.server, .server, nil), (.serverCopy, .serverCopy, nil),
    ]
    for (a, b, k) in pairs {
        expect(StorageSwitchKind.of(from: a, to: b) == k, "SX3 T9: \(a) > \(b) is \(String(describing: k))")
        if let k { expect(k.target == b, "SX3 T9: \(k) lands in \(b)") }
    }
    expect(StorageSwitchKind.toServer.usesMigration && StorageSwitchKind.toCopy.usesMigration
           && !StorageSwitchKind.copyFromServer.usesMigration && !StorageSwitchKind.toLocal.usesMigration,
           "SX3 T9: only M1 > M2 and M1 > M3 are the migration")
    expect(StorageSwitchFlow(project: "Orbit", facts: t9Facts(.server)).targets == [.local, .serverCopy], "SX3 T9: M2 offers M1 and M3")
    expect(StorageSwitchFlow(project: "Orbit", facts: t9Facts(.server, org: t9Org(allowLocal: false))).targets == [.serverCopy],
           "SX3 T9: M1 is not offered when the organization forbids it")
    expect(StorageSwitchFlow(project: "Orbit", facts: t9Facts(.serverCopy, org: .unknown)).targets == [.server],
           "SX3 T9: M1 is not offered when the policy is unknown")
    expect(StorageSwitchFlow(project: "Orbit", facts: t9Facts(.local)).targets == [.server, .serverCopy], "SX3 T9: M1 offers M2 and M3")
}

/// The confirmation texts of each switch, the synced-folder notice and the hand-over to the app-T7 migration screen.
func sx3T9Confirmations() {
    let dry = MigrationDryRun(files: 120, bytes: 2_400_000_000, recordingBytes: 2_100_000_000, removeFiles: 80, removeBytes: 2_200_000_000)
    // M1 > M2 and M1 > M3: the app-T7 screen, its texts
    var m2 = StorageSwitchFlow(project: "Orbit", facts: t9Facts(.local))
    expect(m2.choose(.server, plan: nil) == nil && m2.canConfirm && m2.confirmation == nil, "SX3 T9: M1 > M2 confirms on the migration screen")
    expect(m2.migrationScreen(dryRun: dry)?.confirmation?.key == "storage.toServer.m", "SX3 T9: M1 > M2 in a plain folder says removed after the check")
    var m3 = StorageSwitchFlow(project: "Orbit", facts: t9Facts(.local))
    _ = m3.choose(.serverCopy, plan: nil)
    expect(m3.migrationScreen(dryRun: dry)?.confirmation?.key == "storage.toCopy.m", "SX3 T9: M1 > M3 says nothing is removed")
    expect(m3.confirm() == .toCopy && m3.phase == .running(.toCopy) && m3.mode == .local, "SX3 T9: M1 > M3 runs and stays M1 until the flip")

    // M2 > M3
    var c = StorageSwitchFlow(project: "Orbit", facts: t9Facts(.server))
    _ = c.choose(.serverCopy, plan: t9Plan)
    expect(c.confirmation == MigrationText("storage.toCopyFromServer.m", ["size": StorageMigrationScreen.size(t9Plan.bytes)]),
           "SX3 T9: M2 > M3 shows the download size")
    expect(c.notice == nil && c.migrationScreen(dryRun: dry) == nil, "SX3 T9: M2 > M3 in a plain folder has no synced notice")
    var cs = StorageSwitchFlow(project: "Orbit", facts: t9Facts(.server, folder: .synced(.googleDrive)))
    _ = cs.choose(.serverCopy, plan: t9Plan)
    expect(cs.notice?.key == "storage.m3.syncedFolder", "SX3 T9: M2 > M3 into Google Drive says the copy is shared")

    // M3 > M2, then cancel
    var s = StorageSwitchFlow(project: "Orbit", facts: t9Facts(.serverCopy))
    _ = s.choose(.server, plan: StorageSwitchPlan(count: 40, bytes: 900_000_000, changed: ["live/2026-11-02-kickoff/notes.md"]))
    expect(s.confirmation?.key == "storage.toServerFromCopy.m" && s.canConfirm, "SX3 T9: M3 > M2 says the copy goes and changed files are saved aside")
    s.cancel()
    expect(s.phase == .choosing && s.target == nil && s.mode == .serverCopy && s.confirm() == nil, "SX3 T9: cancel runs nothing")
}

/// Back to M1: the confirmation names the size and the expired-recordings count.
func sx3T9ToLocalExpired() {
    for from in [StorageMode.server, .serverCopy] {
        var f = StorageSwitchFlow(project: "Orbit", facts: t9Facts(from, org: t9Org(allowLocal: true)))
        expect(f.choose(.local, plan: t9Plan) == nil, "SX3 T9: \(from) > M1 may start in an org that allows M1")
        expect(f.confirmation == MigrationText("storage.toLocal.m", ["size": StorageMigrationScreen.size(t9Plan.bytes), "n": "2"]),
               "SX3 T9: \(from) > M1 shows 2 expired recordings")
        expect(f.confirm() == .toLocal && f.mode == from, "SX3 T9: \(from) > M1 runs and stays \(from) until the flip")
    }
    var none = StorageSwitchFlow(project: "Orbit", facts: t9Facts(.server))
    _ = none.choose(.local, plan: StorageSwitchPlan(count: 3, bytes: 4_000))
    expect(none.confirmation?.args["n"] == "0", "SX3 T9: no expired recordings reads 0")
}

/// A project moved to M1 on another Mac: this Mac names that Mac and offers nothing.
func sx3T9KeptOnAnotherMac() {
    var f = StorageSwitchFlow(project: "Orbit", facts: t9Facts(.local, kept: t9Mike))
    expect(f.keptElsewhere == MigrationText("storage.otherMac", ["mac": t9Mike]), "SX3 T9: kept on \(t9Mike) is shown")
    expect(f.targets.isEmpty, "SX3 T9: no switch is offered for a project kept on another Mac")
    for to in StorageMode.allCases {
        expect(f.choose(to, plan: t9Plan) == .keptOnAnotherMac(t9Mike) && f.confirm() == nil, "SX3 T9: \(to) is refused there")
    }
    expect(StorageSwitchFlow(project: "Orbit", facts: t9Facts(.local)).keptElsewhere == nil, "SX3 T9: a plain M1 project is not kept elsewhere")
    expect(StorageSwitchFlow(project: "Orbit", facts: t9Facts(.local, kept: "")).keptElsewhere == nil
           && StorageSwitchFlow(project: "Orbit", facts: t9Facts(.local, kept: "")).targets.isEmpty,
           "SX3 T9: an unnamed other Mac shows no empty name and still offers nothing")
}

/// Engine answers after a run: the mode is what the host read back, never guessed from the status.
func sx3T9EngineAnswers() {
    func running(_ from: StorageMode, _ to: StorageMode) -> StorageSwitchFlow {
        var f = StorageSwitchFlow(project: "Orbit", facts: t9Facts(from))
        _ = f.choose(to, plan: t9Plan)
        _ = f.confirm()
        return f
    }
    var done = running(.server, .serverCopy)
    done.finish(status: "done", reason: nil, modeNow: .serverCopy)
    expect(done.mode == .serverCopy && done.phase == .done(.copyFromServer) && done.message == nil && !done.canContinue, "SX3 T9: M2 > M3 done")

    // before the flip: old mode, "interrupted, nothing deleted"
    for (status, reason) in [("blocked", "conflict"), ("waiting", "no_backup_copy"), ("blocked", "kept_files"), ("incomplete", "server_changed")] {
        var f = running(.serverCopy, .server)
        f.finish(status: status, reason: reason, modeNow: .serverCopy)
        expect(f.mode == .serverCopy && f.phase == .interrupted(.serverFromCopy, reason: reason) && f.canContinue,
               "SX3 T9: \(status) \(reason) stays M3")
        expect(f.message?.key == "storage.switch.interrupted", "SX3 T9: \(reason) says the old mode is kept")
        expect(f.resume() == .serverFromCopy && f.phase == .running(.serverFromCopy), "SX3 T9: Continue runs it again")
    }
    var bad = running(.server, .local)
    bad.finish(status: "incomplete", reason: "verify_failed", modeNow: .server)
    expect(bad.message?.key == "storage.switch.checksumFailed" && bad.mode == .server, "SX3 T9: a checksum failure says so and keeps M2")

    // after the flip (to M1 the server delete is last): new mode, no "old mode" text
    for (status, reason) in [("delete_pending", "server_delete_failed"), ("blocked", "local_file_missing")] {
        var f = running(.serverCopy, .local)
        f.finish(status: status, reason: reason, modeNow: .local)
        expect(f.mode == .local && f.phase == .finishing(.toLocal, reason: reason) && f.canContinue,
               "SX3 T9: \(status) after the flip is M1 with a step left")
        expect(f.message?.key != "storage.switch.interrupted", "SX3 T9: \(status) never claims the old mode")
        expect(f.resume() == .toLocal, "SX3 T9: Continue finishes the server delete")
    }
    // a "done" whose flip the host does not confirm is not done
    var odd = running(.server, .serverCopy)
    odd.finish(status: "done", reason: nil, modeNow: .server)
    expect(odd.mode == .server && odd.phase == .interrupted(.copyFromServer, reason: "flip_failed"), "SX3 T9: done without the flip is interrupted")
    // a hash mismatch shows only in the per-file reasons: it still reads as a checksum failure
    var mism = running(.server, .serverCopy)
    mism.finish(status: "blocked", reason: "download_failed", failed: ["download_failed", "hmac_mismatch"], modeNow: .server)
    expect(mism.message?.key == "storage.switch.checksumFailed" && mism.mode == .server, "SX3 T9: a per-file hmac_mismatch says checksum")
    // busy on a resume after the flip keeps the left step
    var late = running(.server, .local)
    late.finish(status: "delete_pending", reason: "server_delete_failed", modeNow: .local)
    _ = late.resume()
    late.finish(status: "busy", reason: nil, modeNow: .local)
    expect(late.mode == .local && late.canContinue && late.phase == .finishing(.toLocal, reason: "busy") && late.refusal == nil,
           "SX3 T9: busy after the flip still offers to finish the server delete")

    // after an app restart: the host rebuilds the flow from the engine's saved switch state
    let before = StorageSwitchFlow.restored(project: "Orbit", facts: t9Facts(.serverCopy), kind: .toLocal, modeNow: .serverCopy)
    expect(before.mode == .serverCopy && before.phase == .interrupted(.toLocal, reason: "restart")
           && before.message?.key == "storage.switch.interrupted" && before.canContinue,
           "SX3 T9: a restart before the flip is interrupted in the old mode")
    var again = before
    expect(again.resume() == .toLocal, "SX3 T9: a restored switch resumes without a plan in memory")
    var forbid = StorageSwitchFlow.restored(project: "Orbit", facts: t9Facts(.serverCopy, org: t9Org(allowLocal: false)),
                                            kind: .toLocal, modeNow: .serverCopy)
    let held = forbid.phase
    expect(forbid.resume() == nil && forbid.phase == held && forbid.mode == .serverCopy && forbid.refusal == .orgForbidsLocal,
           "SX3 T9: a restored resume refused by the organization changes nothing")
    var after = StorageSwitchFlow.restored(project: "Orbit", facts: t9Facts(.local), kind: .toLocal, modeNow: .local)
    expect(after.phase == .finishing(.toLocal, reason: "restart") && after.message == nil && after.resume() == .toLocal,
           "SX3 T9: a restart after the flip finishes the left step")
    let odd2 = StorageSwitchFlow.restored(project: "Orbit", facts: t9Facts(.local), kind: .copyFromServer, modeNow: .local)
    expect(odd2.phase == .choosing && odd2.target == nil && !odd2.canContinue, "SX3 T9: a saved state that fits no side restores nothing")

    // an answer with no run is ignored
    var idle = StorageSwitchFlow(project: "Orbit", facts: t9Facts(.server))
    idle.finish(status: "done", reason: nil, modeNow: .local)
    expect(idle.mode == .server && idle.phase == .choosing, "SX3 T9: an answer without a run changes nothing")
}
