import Foundation
import LiveTipsCore

// PB-122 (SX3) app-T6: the CoreChecks of sync by mode (spec 1A.1, decision 3, owner answers 8 and 2d).
func sx3CheckT6() async {
    // "Don't sync this call": refused in M2 and M3, still works in M1 (answer 8); allowing a call again always works
    expect(CallSync.skipAllowed(.local, skip: true), "SX3 T6: M1 may still skip a call")
    expect(!CallSync.skipAllowed(.server, skip: true) && !CallSync.skipAllowed(.serverCopy, skip: true), "SX3 T6: M2 and M3 refuse skipping a call")
    expect(CallSync.skipAllowed(.local, skip: false) && CallSync.skipAllowed(.server, skip: false) && CallSync.skipAllowed(.serverCopy, skip: false),
           "SX3 T6: allowing a call again is always possible")
    expect(CallSync.offersSyncChoices(.local) && !CallSync.offersSyncChoices(.server) && !CallSync.offersSyncChoices(.serverCopy),
           "SX3 T6: the Sync toggle and Don't sync are offered in M1 only")

    // sync is always on in M2 and M3, the toggle decides in M1; the flag off means M1 for every project
    var p = Project(name: "Orbit", slug: "orbit", root: "/p/orbit")
    expect(!CallSync.syncs(p, flagOn: true) && !CallSync.syncs(p, flagOn: false), "SX3 T6: M1 with the toggle off does not sync")
    p.serverSync = true
    expect(CallSync.syncs(p, flagOn: true) && CallSync.syncs(p, flagOn: false), "SX3 T6: M1 with the toggle on syncs, as before")
    for m in [StorageMode.server, .serverCopy] {
        var q = Project(name: "Orbit", slug: "orbit", root: "/p/orbit"); q.storageMode = m
        expect(CallSync.syncs(q, flagOn: true), "SX3 T6: \(m.rawValue) syncs with the toggle off")
        expect(CallSync.mode(of: q, flagOn: true) == m, "SX3 T6: \(m.rawValue) is read while the flag is on")
        expect(CallSync.mode(of: q, flagOn: false) == .local && !CallSync.syncs(q, flagOn: false), "SX3 T6: \(m.rawValue) acts as M1 while the flag is off")
    }

    // a Don't sync left from M1 does not apply in M2 and M3, and is kept in M1
    var st = CallSync.State(); st.skip = true
    expect(!CallSync.effective(st, mode: .server).skip && !CallSync.effective(st, mode: .serverCopy).skip, "SX3 T6: M2 and M3 ignore an old Don't sync")
    expect(CallSync.effective(st, mode: .local).skip, "SX3 T6: M1 keeps Don't sync")
    expect(CallSync.status(CallSync.effective(st, mode: .server), syncing: false) == .waiting
           && CallSync.status(CallSync.effective(st, mode: .local), syncing: false) == .skipped, "SX3 T6: the line says skipped in M1 only")
    expect(CallSync.sends(CallSync.effective(st, mode: .server)) && !CallSync.sends(CallSync.effective(st, mode: .local)),
           "SX3 T6: an old Don't sync does not stop the sync in M2")

    // the call page line: where the call is, with the spec's keys
    expect(CallSync.whereKey(.local) == "call.where.local" && CallSync.whereKey(.server) == "call.where.server"
           && CallSync.whereKey(.serverCopy) == "call.where.copy", "SX3 T6: the where line keys")

    // the service goes through the same functions (CallSyncService is app code, so the source is pinned)
    let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    func src(_ f: String) -> String { (try? String(contentsOf: root.appendingPathComponent("LiveTips/\(f)"), encoding: .utf8)) ?? "" }
    let svc = src("CallSyncService.swift")
    if let r = svc.range(of: "func setSkip(") {
        let body = String(svc[r.lowerBound...].prefix(260))
        expect(body.contains("guard CallSync.skipAllowed(mode(for: t), skip: skip) else { return }"), "SX3 T6: setSkip is refused in M2 and M3")
    } else { expect(false, "SX3 T6: setSkip exists") }
    expect(svc.contains("CallSync.syncs(p, flagOn: sx3On)"), "SX3 T6: the project gate reads the mode")
    expect(svc.contains("if mode(of: p).onServer, st.skip {") && svc.contains("CallSync.update(path) { $0.skip = false }"),
           "SX3 T6: a Don't sync left from M1 is cleared on disk before a sync in M2 and M3")
    expect(src("CallPage.swift").contains("serverSync.offersSkip(file)"), "SX3 T6: the call menu hides Don't sync in M2 and M3")
    expect(src("ServerSyncRow.swift").contains("if sync.offersSkip(file)"), "SX3 T6: the call line hides Don't sync in M2 and M3")
    expect(src("SettingsSearchUI.swift").contains("CallSync.offersSyncChoices(CallSyncService.shared.mode(of: p))"), "SX3 T6: the Sync toggle is M1 only")

    // answer 2d: the Postgres sheet copy still leaves the Verbatim block out in every mode
    let sheet = #"{"schema":"pacenote.sheet/1","id":"s1","title":"Orbit","blocks":[{"id":"b-my_focus","type":"my_focus","title":"Focus","visible":true,"only_if_data":false,"order":0,"edited_by_user":false,"facts":[]},{"id":"b-verbatim-aa11","type":"verbatim","title":"Script","visible":true,"only_if_data":false,"order":1,"edited_by_user":false,"facts":[],"verbatim":{"text":"PASTED-SECRET-7731"}}]}"#
    let body = String(data: CallSync.json(CallSync.sheetBody(Data(sheet.utf8)) ?? [:]), encoding: .utf8) ?? ""
    expect(body.contains("b-my_focus") && !body.contains("PASTED-SECRET-7731") && !body.contains("b-verbatim-aa11") && !body.contains("\"verbatim\""),
           "SX3 T6: the Postgres sheet copy leaves the Verbatim block out")
}
