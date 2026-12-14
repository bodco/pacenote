import Foundation
import LiveTipsCore

// PB-122 (SX3) app-T10: the CoreChecks of delete, export and retention (spec 4.5, PB-6 interplay).
func sx3CheckT10() async {
    sx3T10DeleteChoice()
    sx3T10QuickDelete()
    sx3T10Retention()
    sx3T10Export()
    sx3T10Wiring()
}

/// A call that is in Pacenote, on this Mac and on the server, with the account that holds it.
private func t10Facts() -> DeleteFacts {
    var f = DeleteFacts()
    f.recordExists = true
    f.localFiles = 2
    var st = CallSync.State(); st.callID = "c-1"
    f.serverState = st
    f.me = PacenoteServer.Me(email: "mike@example.com", name: "Mike", orgs: [], userID: "u-1")
    return f
}

/// The failing-first test of the row: in M2 delete without a choice deletes nothing.
func sx3T10DeleteChoice() {
    let ids = DeleteIDs()
    for m in [StorageMode.server, .serverCopy] {
        var s = CallDeleteSheet(title: "Orbit sync", facts: t10Facts(), mode: m)
        expect(s.needsChoice && s.choice == nil && s.hasPlan, "SX3 T10: \(m.rawValue) opens with ticks and asks for a choice")
        expect(s.entry(callKey: "k", project: "orbit", ids: ids) == nil, "SX3 T10: in \(m.rawValue) delete without a choice deletes nothing")
        expect(!s.canConfirm, "SX3 T10: in \(m.rawValue) the plain Delete button stays off without a choice")
        s.choose(.exportFirst)
        expect(s.entry(callKey: "k", project: "orbit", ids: ids) == nil && !s.canConfirm, "SX3 T10: in \(m.rawValue) Export first deletes nothing")
        s.choose(.deleteEverywhere)
        let e = s.entry(callKey: "k", project: "orbit", ids: ids)
        expect(e?.plan == [.server, .local, .pacenote] && s.canConfirm, "SX3 T10: in \(m.rawValue) Delete everywhere runs the ticked places")
        // Delete everywhere with nothing ticked still runs nothing
        var none = CallDeleteSheet(title: "Orbit sync", facts: DeleteFacts(), mode: m)
        none.choose(.deleteEverywhere)
        expect(none.entry(callKey: "k", project: "orbit", ids: ids) == nil && !none.hasPlan, "SX3 T10: in \(m.rawValue) Delete everywhere with nothing ticked runs nothing")
    }
    // M1 (and every project while the flag is off) keeps PB-6 as it is: no choice, the ticks decide
    let m1 = CallDeleteSheet(title: "Orbit sync", facts: t10Facts())
    expect(!m1.needsChoice && m1.mode == .local && m1.canConfirm && m1.entry(callKey: "k", project: "orbit", ids: ids) != nil,
           "SX3 T10: M1 deletes as before, without the choice")
    expect(SX3Delete.needsChoice(.server) && SX3Delete.needsChoice(.serverCopy) && !SX3Delete.needsChoice(.local), "SX3 T10: M2 and M3 ask")
    expect(!SX3Delete.mayRun(.server, choice: nil) && !SX3Delete.mayRun(.server, choice: .exportFirst) && SX3Delete.mayRun(.server, choice: .deleteEverywhere)
           && SX3Delete.mayRun(.local, choice: nil), "SX3 T10: only Delete everywhere lets an M2 delete run")
    expect(SX3Delete.accountNeedsChoice(flagOn: true) && !SX3Delete.accountNeedsChoice(flagOn: false), "SX3 T10: Delete server data asks while the flag is on")
}

/// The call page's quick "Delete from server…" skips the choice, so it is M1 only.
func sx3T10QuickDelete() {
    var st = CallSync.State(); st.callID = "c-1"
    expect(CallSync.canQuickDelete(st, mode: .local), "SX3 T10: M1 keeps Delete from server")
    expect(!CallSync.canQuickDelete(st, mode: .server) && !CallSync.canQuickDelete(st, mode: .serverCopy), "SX3 T10: M2 and M3 have no quick server delete")
    expect(!CallSync.canQuickDelete(nil, mode: .local) && !CallSync.canQuickDelete(CallSync.State(), mode: .local), "SX3 T10: nothing on the server, nothing to offer")
}

/// The in-app 14-day notice.
func sx3T10Retention() {
    let now = Date(timeIntervalSince1970: 1_800_000_000)
    let day: TimeInterval = 86_400
    func iso(_ d: Date) -> String { let f = ISO8601DateFormatter(); f.formatOptions = [.withInternetDateTime]; return f.string(from: d) }
    func item(_ kind: String = "recording", owner: String = "u-1", state: String = "confirmed", current: Any = true, expires: Any?) -> [String: Any] {
        var o: [String: Any] = ["kind": kind, "owner_id": owner, "state": state, "current": current]
        if let e = expires { o["expires_at"] = e }
        return o
    }
    let items: [Any] = [
        item(expires: iso(now.addingTimeInterval(3 * day + 60))),          // counts, 4 days (rounded up)
        item(expires: "2027-01-15T10:00:00.250Z"),                           // fractional seconds read
        item("transcript", expires: iso(now.addingTimeInterval(day))),      // not a recording
        item(owner: "u-2", expires: iso(now.addingTimeInterval(day))),      // a colleague's
        item(state: "deleted", expires: iso(now.addingTimeInterval(day))),  // deleted
        item(state: "pending_verification", expires: iso(now.addingTimeInterval(day))),
        item(current: false, expires: iso(now.addingTimeInterval(day))),    // a replaced revision
        item(expires: nil), item(expires: 5), "odd",
    ]
    let page: [String: Any] = ["items": items, "next_cursor": "abc+/="]
    let dates = SX3Retention.expiries(page, ownerID: "u-1")
    expect(dates.count == 2, "SX3 T10: only the person's confirmed current recordings with a date count")
    expect(SX3Retention.expiries(page, ownerID: "").isEmpty && SX3Retention.expiries(["items": "x"], ownerID: "u-1").isEmpty, "SX3 T10: no owner or an odd page counts nothing")
    expect(SX3Retention.nextCursor(page) == "abc+/=" && SX3Retention.nextCursor(["next_cursor": ""]) == nil && SX3Retention.nextCursor(["next_cursor": NSNull()]) == nil,
           "SX3 T10: next_cursor read, an empty one ends")
    let n = SX3Retention.notice([now.addingTimeInterval(3 * day + 60), now.addingTimeInterval(13 * day), now.addingTimeInterval(14 * day + 1), now.addingTimeInterval(-day)], now: now)
    expect(n == DeleteText("storage.retention.notice", ["n": "2", "days": "4"]), "SX3 T10: two recordings within 14 days, the first in 4 days")
    expect(SX3Retention.notice([now.addingTimeInterval(60)], now: now)?.args["days"] == "1", "SX3 T10: less than a day says 1")
    expect(SX3Retention.notice([now.addingTimeInterval(15 * day), now.addingTimeInterval(-60)], now: now) == nil && SX3Retention.notice([], now: now) == nil,
           "SX3 T10: nothing within 14 days, no notice")
    expect(SX3Retention.listPath(projectID: "p-1", cursor: "abc+/=") == "/v1/objects?project_id=p-1&kind=recording&current_only=true&limit=500&cursor=abc%2B%2F%3D"
           && !SX3Retention.listPath(projectID: "p-1", cursor: nil).contains("cursor"), "SX3 T10: the list path, the cursor encoded")
    let projects = Data(#"[{"id":"p-1","local_slug":"orbit"},{"id":"p-1"},{"id":""},{"name":"x"},{"id":"p-2"}]"#.utf8)
    expect(SX3Retention.projectIDs(projects) == ["p-1", "p-2"] && SX3Retention.projectIDs(Data("{}".utf8)).isEmpty, "SX3 T10: project ids once each")
}

/// The Export result's line: only expired recordings are named.
func sx3T10Export() {
    let rows: [(kind: String, reason: String)] = [("recording", "expired"), ("recording", "expired"), ("transcript", "expired"), ("recording", "deleted")]
    expect(SX3Export.missingText(rows) == DeleteText("storage.export.missing", ["n": "2"]), "SX3 T10: two expired recordings named")
    expect(SX3Export.missingText([("recording", "deleted")]) == nil && SX3Export.missingText([]) == nil, "SX3 T10: no expired recording, no line")
}

/// The app code goes through the same functions (LiveTips is app code, so the source is pinned).
func sx3T10Wiring() {
    let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    func src(_ f: String) -> String { (try? String(contentsOf: root.appendingPathComponent("LiveTips/\(f)"), encoding: .utf8)) ?? "" }
    let flow = src("CallDeleteFlow.swift"), view = src("CallDeleteSheetView.swift"), acct = src("AccountSettingsPane.swift")
    expect(flow.contains("SX3Flag.on(AppConfig.load(from: AppPaths.config))") && flow.contains("flagOn ? StorageMode.parse(stored) : .local")
           && flow.contains("mode: mode"), "SX3 T10: the flow passes the project's mode (M1 while the flag is off) to the sheet")
    expect(flow.contains("s.choose(.deleteEverywhere)") && flow.contains("func exportFirst()"), "SX3 T10: the flow has Export first and Delete everywhere")
    if let r = view.range(of: "if sheet.needsChoice {") {
        let body = String(view[r.lowerBound...].prefix(900))
        expect(body.contains("storage.delete.exportFirst") && body.contains("storage.delete.everywhere") && body.contains("storage.delete.choose"),
               "SX3 T10: the M2 and M3 footer shows the choice")
        if let ex = body.range(of: "storage.delete.exportFirst") {
            expect(String(body[ex.lowerBound...].prefix(200)).contains(".keyboardShortcut(.defaultAction)"), "SX3 T10: Export first is the default button")
        }
        if let de = body.range(of: "storage.delete.everywhere\")") {
            expect(!String(body[de.lowerBound...].prefix(160)).contains(".defaultAction"), "SX3 T10: Delete everywhere is never the default")
        }
    } else { expect(false, "SX3 T10: the sheet view asks for the choice") }
    expect(acct.contains("SX3Delete.accountNeedsChoice(flagOn: sx3)") && acct.contains("storage.delete.exportFirst"), "SX3 T10: Delete server data asks Export first")
    expect(acct.contains("SX3Retention.notice(") && acct.contains("SX3Retention.expiries(") && acct.contains("SX3Retention.listPath("),
           "SX3 T10: the Account pane loads the retention notice through the model")
    // the call page's quick "Delete from server…" is offered in M1 only
    let svc = src("CallSyncService.swift"), page = src("CallPage.swift")
    if let r = svc.range(of: "func canDelete(_ t: String) -> Bool {") {
        expect(String(svc[r.upperBound...].prefix(200)).contains("CallSync.canQuickDelete(cachedState(for: t), mode: mode(for: t))"),
               "SX3 T10: Delete from server… is offered in M1 only (canQuickDelete with the call's mode)")
    } else { expect(false, "SX3 T10: CallSyncService.canDelete is there") }
    expect(page.contains("if serverSync.canDelete(file)"), "SX3 T10: the call page menu asks the gated canDelete")
}
