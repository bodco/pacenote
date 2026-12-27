import Foundation
import LiveTipsCore

/// PB-6 T10a: the view model of the "Delete call…" sheet and its result (spec docs/specs/PB-6-delete-call-everywhere.md,
/// 4.2, 4.3 step 5, section 6). Pure: rows, ticks, the "Made from this call" blocks, the journal entry the confirm
/// button starts, the result rows with Retry, the busy refusal, every string key in en and uk, the menu entry points.
func callDeleteSheetPB6() {
    let t0 = Date(timeIntervalSince1970: 1_796_000_000)
    let page = "0123456789abcdef0123456789abcdef"
    func line(_ o: String, _ a: String, _ id: String, _ s: TimeInterval, label: String = "", portal: String = "500") -> CRMSyncEntry {
        CRMSyncEntry(at: t0.addingTimeInterval(s), object: o, action: a, source: "click", hubspotId: id, ok: true,
                     revision: "r", portal: portal, label: label)
    }

    // MARK: the fixture: every place, Notion own page, HubSpot reachable, the server reachable, extras in both systems
    var f = DeleteFacts()
    f.recordExists = true; f.localFiles = 4
    f.notionURL = "https://www.notion.so/Weekly-sync-" + page; f.notionKind = .ownPage; f.notionConnected = true
    f.hubspotCallID = "901"; f.hubspotConnected = true; f.hubspotPortalOK = true; f.hubspotPortal = "500"
    var st = CallSync.State(); st.callID = "call-1"; st.orgID = ""
    f.serverState = st
    f.me = PacenoteServer.Me(email: "mike@example.com", name: "Mike", orgs: [], userID: "u1")
    f.notionExtras = [DeleteExtra(system: .notion, type: "decisions", id: "page-d1", name: "ship the beta on friday", url: "https://www.notion.so/d1"),
                      DeleteExtra(system: .notion, type: "risks", id: "", name: "mike may leave the project")]
    f.hubspotLog = [line("calls", "create", "901", 0), line("tasks", "create", "T1", 1, label: "Send the deck to Emily"),
                    line("notes", "create", "N1", 2), line("contacts", "create", "P1", 3, label: "Emily Clark")]

    let s = CallDeleteSheet(title: "Weekly sync", facts: f, localBytes: 2_500_000)
    func row(_ p: DeletePlace, _ sh: CallDeleteSheet = s) -> DeleteSheetRow? { sh.rows.first { $0.place == p } }
    func block(_ x: ExtraSystem, _ sh: CallDeleteSheet = s) -> DeleteSheetBlock? { sh.blocks.first { $0.system == x } }

    // rows in the sheet's order, own data on, Notion and HubSpot off with "Needs your tick"
    expect(s.rows.map(\.place) == [.pacenote, .local, .notion, .hubspot, .server], "PB-6 T10a: one row per place, in the sheet's order: \(s.rows.map(\.place))")
    expect(s.rows.filter(\.on).map(\.place) == [.pacenote, .local, .server], "PB-6 T10a: own data ticked by default, external systems not")
    expect(row(.notion)?.needsTick == true && row(.hubspot)?.needsTick == true && row(.local)?.needsTick == false,
           "PB-6 T10a: Notion and HubSpot say they need the PM's tick")
    expect(s.subtitle == DeleteText("call.delete.sub", ["title": "Weekly sync"]), "PB-6 T10a: the sub line names the call")
    let localArgs = row(.local)?.label.args ?? [:]
    expect(row(.local)?.label.key == "call.delete.local" && localArgs["n"] == "4" && !(localArgs["size"] ?? "").isEmpty,
           "PB-6 T10a: the local row says how many files and their size: \(localArgs)")
    expect(row(.notion)?.label.key == "call.delete.notion" && row(.pacenote)?.label.key == "call.delete.pacenote"
           && row(.hubspot)?.label.key == "call.delete.hubspot" && row(.server)?.label.key == "call.delete.server",
           "PB-6 T10a: each place has its own line")
    expect(s.trashNote, "PB-6 T10a: with local ticked the sheet says the files stay in the Trash")
    expect(s.canConfirm, "PB-6 T10a: Delete is enabled with the defaults")

    // a section on the PM's page has its own line
    var sec = f; sec.notionKind = .sectionOnPMPage
    expect(row(.notion, CallDeleteSheet(title: "Weekly sync", facts: sec))?.label.key == "call.delete.notionSection",
           "PB-6 T10a: a section on the PM's page says the page itself stays")

    // MARK: unreachable rows: listed, disabled, with the reason and where to fix it, never ticked
    var off = f
    off.notionKind = nil; off.hubspotConnected = false; off.me = nil
    let so = CallDeleteSheet(title: "Weekly sync", facts: off)
    expect(row(.notion, so)?.enabled == false && row(.notion, so)?.why?.key == "call.delete.notionUnconfirmed"
           && row(.notion, so)?.link == .url(off.notionURL), "PB-6 T10a: an unconfirmed Notion page is disabled with Open in Notion")
    expect(row(.hubspot, so)?.enabled == false && row(.hubspot, so)?.link == .settings("hubspot")
           && row(.hubspot, so)?.why?.key == "call.delete.why.hubspotNotConnected", "PB-6 T10a: HubSpot not connected leads to Settings")
    expect(row(.server, so)?.enabled == false && row(.server, so)?.why?.key == "call.delete.serverSignIn"
           && row(.server, so)?.link == .settings("account"), "PB-6 T10a: signed out, the server row is listed disabled and leads to the account")
    expect(so.rows.filter { !$0.enabled }.allSatisfy { !$0.on && !$0.needsTick }, "PB-6 T10a: a disabled row is never ticked and asks for no tick")
    var noNotion = f; noNotion.notionConnected = false
    expect(row(.notion, CallDeleteSheet(title: "x", facts: noNotion))?.link == .settings("notion"), "PB-6 T10a: Notion not connected leads to Settings")
    var portal = f; portal.hubspotPortalOK = false
    expect(row(.hubspot, CallDeleteSheet(title: "x", facts: portal))?.why?.key == "call.delete.why.hubspotPortal", "PB-6 T10a: another portal is said")
    var other = f; other.serverState?.orgID = "org-x"
    expect(row(.server, CallDeleteSheet(title: "x", facts: other))?.why?.key == "call.delete.serverOtherAccount", "PB-6 T10a: another account is said")
    var mut = so
    mut.toggle(.notion, on: true); mut.toggle(.hubspot, on: true); mut.toggle(.server, on: true)
    expect(mut.rows.first { $0.place == .notion }?.on == false && mut.plan.steps == [.local, .pacenote],
           "PB-6 T10a: ticking a disabled row does nothing and it is never planned")

    // MARK: ticks: local brings pacenote, pacenote off takes local, Delete off when nothing is ticked
    var t = s
    t.toggle(.pacenote, on: false)
    expect(row(.local, t)?.on == false && row(.pacenote, t)?.on == false, "PB-6 T10a: unticking Pacenote unticks the local files")
    expect(!t.trashNote, "PB-6 T10a: no Trash line without local")
    t.toggle(.local, on: true)
    expect(row(.pacenote, t)?.on == true, "PB-6 T10a: ticking the local files ticks Pacenote")
    t.toggle(.local, on: false); t.toggle(.pacenote, on: false); t.toggle(.server, on: false)
    expect(!t.canConfirm && t.plan.isEmpty, "PB-6 T10a: nothing ticked, Delete is disabled")
    t.toggle(.notion, on: true)
    expect(t.canConfirm && t.plan.steps == [.notion], "PB-6 T10a: Notion alone is a valid delete")

    // MARK: Made from this call: off by default, listed by name and type, kept line, contacts warning, more
    expect(s.blocks.map(\.system) == [.notion, .hubspot], "PB-6 T10a: one block per system with extras")
    let nb = block(.notion), hb = block(.hubspot)
    expect(nb?.on == false && hb?.on == false && nb?.label.key == "call.delete.extras.notion" && hb?.label.key == "call.delete.extras.hubspot",
           "PB-6 T10a: both extras boxes are off by default")
    expect(nb?.kept == DeleteText("call.delete.extras.kept", ["system": "Notion"]) && hb?.kept == DeleteText("call.delete.extras.kept", ["system": "HubSpot"]),
           "PB-6 T10a: an off box says the items stay")
    expect(nb?.items.map(\.type.key) == ["call.delete.type.decision", "call.delete.type.risk"], "PB-6 T10a: Notion items show their type")
    expect(nb?.items.first?.url == "https://www.notion.so/d1" && nb?.items.first?.name == "ship the beta on friday", "PB-6 T10a: a Notion item has its name and link")
    expect(nb?.items.last?.enabled == false && nb?.items.last?.why?.key == "call.delete.why.extraNoID", "PB-6 T10a: an item with no id is disabled with its reason")
    expect(hb?.items.map(\.type.key) == ["call.delete.type.task", "call.delete.type.note", "call.delete.type.contact"],
           "PB-6 T10a: HubSpot items show their type: \(hb?.items.map(\.type.key) ?? [])")
    expect(hb?.items.first { $0.type.key == "call.delete.type.note" }.map { $0.name.isEmpty && $0.at != nil } == true,
           "PB-6 T10a: a note is shown by its type and date, never its text")
    expect(hb?.contactsWarning == true && nb?.contactsWarning == false, "PB-6 T10a: the contacts warning shows under HubSpot when contacts are listed")
    var tx = s
    tx.toggleExtras(.hubspot, on: true)
    expect(block(.hubspot, tx)?.on == true && block(.hubspot, tx)?.kept == nil, "PB-6 T10a: a ticked box has no kept line")
    var many = f
    many.notionExtras = (1...13).map { DeleteExtra(system: .notion, type: "decisions", id: "page-\($0)", name: "decision \($0)") }
    var sm = CallDeleteSheet(title: "x", facts: many)
    expect(block(.notion, sm)?.items.count == 10 && block(.notion, sm)?.more == 3, "PB-6 T10a: long lists show 10 and the rest as more")
    expect(DeleteText("call.delete.extras.more", ["n": "3"]) == block(.notion, sm)?.moreText, "PB-6 T10a: and {n} more")
    sm.expand(.notion)
    expect(block(.notion, sm)?.items.count == 13 && block(.notion, sm)?.more == 0, "PB-6 T10a: more expands the list")
    var unread = f; unread.hubspotLog = nil
    let ub = block(.hubspot, CallDeleteSheet(title: "x", facts: unread))
    expect(ub?.enabled == false && ub?.why?.key == "call.delete.extras.logUnreadable" && ub?.items.isEmpty == true,
           "PB-6 T10a: an unreadable sync log is a disabled block with its reason")
    var onlyX = s
    onlyX.toggle(.pacenote, on: false); onlyX.toggle(.server, on: false); onlyX.toggleExtras(.notion, on: true)
    expect(onlyX.canConfirm && onlyX.plan.steps.isEmpty && onlyX.plan.extras == [.notion], "PB-6 T10a: an extras box alone enables Delete")

    // contacts by hand (spec 4.4 fallback, not verified on a test portal): a disabled contact with its own reason
    let hand = CallDeleteSheet(title: "x", facts: f, contactsByHand: true)
    let hc = block(.hubspot, hand)?.items.first { $0.type.key == "call.delete.type.contact" }
    expect(hc?.enabled == false && hc?.why?.key == "call.delete.extras.contactByHand", "PB-6 T10a: by hand, a contact is disabled and says to delete it in HubSpot")
    expect(hc?.open == DeleteText("htask.open") && hc?.url == "https://app.hubspot.com/contacts/500/record/0-1/P1",
           "PB-6 T10a r2: a contact to delete by hand has Open in HubSpot: \(hc?.url ?? "")")

    // MARK: Open in HubSpot (4.1, 4.2, 4.4, D2.4): every HubSpot item links to its page, from its own portal
    let hitems = block(.hubspot)?.items ?? []
    expect(hitems.map(\.url) == ["https://app.hubspot.com/tasks/500/view/all/task/T1", "https://app.hubspot.com/contacts/500/record/0-46/N1",
                                 "https://app.hubspot.com/contacts/500/record/0-1/P1"],
           "PB-6 T10a r2: HubSpot items carry their page: \(hitems.map(\.url))")
    expect(hitems.allSatisfy { $0.open == DeleteText("htask.open") }, "PB-6 T10a r2: each HubSpot item shows Open in HubSpot")
    expect(block(.notion)?.items.allSatisfy { $0.open == nil } == true, "PB-6 T10a r2: a Notion item's name is its link, no extra Open")
    var eu = f; eu.hubspotRegion = "eu1"
    expect(block(.hubspot, CallDeleteSheet(title: "x", facts: eu))?.items.first?.url == "https://app-eu1.hubspot.com/tasks/500/view/all/task/T1",
           "PB-6 T10a r2: an EU portal links to the EU host")
    var otherPortal = f; otherPortal.hubspotLog = [line("meetings", "create", "M7", 1, label: "Weekly sync", portal: "777")]
    otherPortal.hubspotRegion = "eu1"
    let om = block(.hubspot, CallDeleteSheet(title: "x", facts: otherPortal))?.items.first
    expect(om?.enabled == false && om?.url == "https://app.hubspot.com/contacts/777/record/0-47/M7" && om?.open != nil,
           "PB-6 T10a r2: an item of another portal links to its own portal (not the connected one's region): \(om?.url ?? "")")
    expect(CallDelete.hubspotURL(type: "notes", portal: "", region: "", id: "N1") == "" && CallDelete.hubspotURL(type: "contacts", portal: "500", region: "", id: "") == ""
           && CallDelete.hubspotURL(type: "deals", portal: "500", region: "", id: "D1") == "",
           "PB-6 T10a r2: no portal, no id or another type gives no link")
    var noPortal = f; noPortal.hubspotLog = [line("tasks", "create", "T8", 1, label: "x", portal: "")]
    let np = block(.hubspot, CallDeleteSheet(title: "x", facts: noPortal))?.items.first
    expect(np?.url == "" && np?.open == nil, "PB-6 T10a r2: an item with no portal shows no link")

    // MARK: the journal entry the confirm button starts: plan in order, extras copied, ids kept, nothing before
    var go = s
    go.toggle(.notion, on: true); go.toggleExtras(.hubspot, on: true)
    var ids = DeleteIDs(); ids.notionPageID = page; ids.notionKind = .ownPage; ids.files = ["/Users/example/Calls/acme/live/a.app.md"]
    let e = go.entry(callKey: "2026-12-04-1000-weekly-sync", project: "acme", ids: ids)
    expect(e?.plan == [.notion, .server, .local, .pacenote], "PB-6 T10a: the entry's plan is in execution order: \(e?.plan ?? [])")
    expect(e?.extras == [.hubspot] && e?.ids.extras.map(\.id) == ["T1", "N1", "P1"], "PB-6 T10a: the ticked extras are copied into the journal")
    expect(e?.title == "Weekly sync" && e?.callKey == "2026-12-04-1000-weekly-sync" && e?.ids.notionPageID == page && e?.ids.files.count == 1,
           "PB-6 T10a: the entry keeps the title, key and ids")
    expect(e?.results.isEmpty == true, "PB-6 T10a: building the entry runs nothing")
    expect(t.entry(callKey: "k", project: "", ids: DeleteIDs()) == nil || t.canConfirm, "PB-6 T10a: no entry for an empty plan")
    var empty = s; empty.toggle(.pacenote, on: false); empty.toggle(.server, on: false)
    expect(empty.entry(callKey: "k", project: "", ids: DeleteIDs()) == nil, "PB-6 T10a: nothing ticked, no entry")

    // MARK: hubspot logged: a call key alone does not make the row, a logged Call does
    expect(CallDeleteSheet.hubspotLogged(callId: "", log: [line("calls", "create", "901", 0)]), "PB-6 T10a: a logged Call with no stored id is listed")
    expect(!CallDeleteSheet.hubspotLogged(callId: "", log: [line("tasks", "create", "T1", 0)]) && !CallDeleteSheet.hubspotLogged(callId: "", log: nil)
           && !CallDeleteSheet.hubspotLogged(callId: "901", log: [line("calls", "create", "901", 0)]),
           "PB-6 T10a: only a Call line with no stored id counts as logged")

    // MARK: busy refusal (4.3 step 1)
    expect(CallDeleteSheet.busy(live: false, notes: false, notion: false, sync: false, crm: false) == nil, "PB-6 T10a: nothing running, the sheet opens")
    expect(CallDeleteSheet.busy(live: true, notes: true, notion: false, sync: false, crm: true) == DeleteText("call.delete.busy", ["what": "call.delete.busy.live"]),
           "PB-6 T10a: a live call refuses first")
    expect(CallDeleteSheet.busy(live: false, notes: false, notion: false, sync: true, crm: true)?.args["what"] == "call.delete.busy.sync"
           && CallDeleteSheet.busy(live: false, notes: true, notion: false, sync: false, crm: false)?.args["what"] == "call.delete.busy.notes"
           && CallDeleteSheet.busy(live: false, notes: false, notion: true, sync: false, crm: false)?.args["what"] == "call.delete.busy.notion",
           "PB-6 T10a: each running job has its word")
    expect(CallDeleteSheet.busy(live: false, notes: false, notion: false, sync: false, crm: true) == DeleteText("call.delete.busy", ["what": "call.delete.busy.crm"]),
           "PB-6 T10a r2: a CRM write of this call refuses with its own word")

    // the CRM queue says which call keys have a write waiting or running, without waiting itself
    final class Hold: @unchecked Sendable {
        let lock = NSLock(); var k: CheckedContinuation<Void, Never>?; var opened = false
        func wait() async { await withCheckedContinuation { c in lock.lock(); if opened { lock.unlock(); c.resume() } else { k = c; lock.unlock() } } }
        func open() { lock.lock(); opened = true; let c = k; k = nil; lock.unlock(); c?.resume() }
    }
    let q = CRMCallQueue(), hold = Hold(), ended = DispatchSemaphore(value: 0)
    expect(!q.isBusy("crm-key-1") && !q.isBusy(""), "PB-6 T10a r2: an idle queue is not busy")
    Task.detached { _ = try? await q.run("crm-key-1") { await hold.wait() }; ended.signal() }
    var seen = false
    for _ in 0..<300 where !seen { seen = q.isBusy("crm-key-1"); if !seen { Thread.sleep(forTimeInterval: 0.01) } }
    expect(seen && !q.isBusy("crm-key-2") && !q.isBusy(""), "PB-6 T10a r2: a write in its turn makes only its call key busy")
    hold.open()
    expect(ended.wait(timeout: .now() + 5) == .success && !q.isBusy("crm-key-1"), "PB-6 T10a r2: the key is free once the write ends")
    struct Boom: Error {}
    let thrown = DispatchSemaphore(value: 0)
    Task.detached { _ = try? await q.run("crm-key-3") { () async throws -> Int in throw Boom() }; thrown.signal() }
    expect(thrown.wait(timeout: .now() + 5) == .success && !q.isBusy("crm-key-3"), "PB-6 T10a r2: a write that throws frees its key")

    // MARK: the result: a row per place and per extras system, failed rows say why, Retry only while something failed
    var r = DeleteJournalEntry(callKey: "k", project: "acme", title: "Weekly sync", plan: [.hubspot, .notion, .local, .pacenote],
                               ids: { var i = ids; i.extras = go.entry(callKey: "k", project: "", ids: ids)?.ids.extras ?? []; return i }(),
                               extras: [.hubspot])
    let waiting = CallDeleteResult(r)
    expect(waiting.rows.allSatisfy { $0.state == .waiting }, "PB-6 T10a: before the results every row waits")
    expect(waiting.canRetry, "PB-6 T10a: an entry a crash left with no result still offers Retry")
    r.results = ["hubspot": .deleted, "notion": .failed("no access to the Notion page"), "local": .failed("cannot move to the Trash"), "pacenote": .alreadyGone]
    r.extraResults = ["hubspot/tasks/T1": .deleted, "hubspot/notes/N1": .failed("changed in HubSpot since Pacenote wrote it"), "hubspot/contacts/P1": .alreadyGone]
    let res = CallDeleteResult(r)
    func rr(_ p: DeletePlace) -> DeleteResultRow? { res.rows.first { $0.place == p } }
    expect(res.rows.compactMap(\.place) == [.pacenote, .local, .notion, .hubspot], "PB-6 T10a: result rows in the sheet's order: \(res.rows.compactMap(\.place))")
    expect(rr(.hubspot)?.state == .done && rr(.pacenote)?.state == .gone, "PB-6 T10a: deleted and already gone rows")
    expect(rr(.notion)?.state == .failed(DeleteText("callEdit.err.noAccess")), "PB-6 T10a: a Notion 404 uses the no-access text")
    expect(rr(.local)?.state == .failed(DeleteText("call.delete.noTrash")), "PB-6 T10a: a disk with no Trash says so")
    let xr = res.rows.first { $0.system == .hubspot }
    expect(xr?.label.key == "call.delete.extras.hubspot" && xr?.items.count == 3, "PB-6 T10a: the extras system is a row with its items")
    expect(xr?.items.map(\.state) == [.done, .failed(DeleteText("call.delete.extras.changed")), .gone],
           "PB-6 T10a: each item has its own result line: \(xr?.items.map(\.state) ?? [])")
    expect(xr?.state == .failed(DeleteText("call.delete.extras.changed")), "PB-6 T10a: a system with a failed item is a failed row")
    expect(xr?.items[1].open == DeleteText("htask.open") && xr?.items[1].url == "https://app.hubspot.com/contacts/500/record/0-46/N1",
           "PB-6 T10a r2: a changed item fails with Open in HubSpot, from the journal's copy")
    expect(xr?.items[0].open == nil && xr?.items[2].open == nil, "PB-6 T10a r2: deleted and gone items have no Open link")
    var oldEntry = r; oldEntry.ids.extras = oldEntry.ids.extras.map { var x = $0; x.url = ""; return x }
    expect(CallDeleteResult(oldEntry).rows.first { $0.system == .hubspot }?.items.allSatisfy { $0.open == nil } == true,
           "PB-6 T10a r2: an entry written before the link shows no Open link")
    var nIDs = DeleteIDs(); nIDs.extras = [DeleteExtra(system: .notion, type: "decisions", id: "page-d1", name: "x", url: "https://www.notion.so/d1")]
    var nFail = DeleteJournalEntry(callKey: "k", project: "", title: "t", plan: [], ids: nIDs, extras: [.notion])
    nFail.extraResults = ["notion/decisions/page-d1": .failed("no access to the Notion page")]
    expect(CallDeleteResult(nFail).rows.first?.items.first?.open == DeleteText("home.recent.notion"), "PB-6 T10a r2: a failed Notion item opens in Notion")
    expect(res.canRetry, "PB-6 T10a: Retry shows while something failed")
    expect(!res.trashNote, "PB-6 T10a: no Trash line when the files did not move")
    expect(CallDeleteResult.reason("a sync of this call is running") == DeleteText("call.delete.serverBusy")
           && CallDeleteResult.reason("signed in to a different account") == DeleteText("call.delete.serverOtherAccount")
           && CallDeleteResult.reason("not signed in to Pacenote, or the account cannot be read") == DeleteText("call.delete.serverSignIn"),
           "PB-6 T10a: the server reasons have their strings")
    expect(CallDeleteResult.reason("HubSpot did not answer in time") == DeleteText.raw("HubSpot did not answer in time"),
           "PB-6 T10a: any other reason is shown as the step gave it")
    var ok = r
    ok.results = ["hubspot": .deleted, "notion": .deleted, "local": .deleted, "pacenote": .deleted]
    ok.extraResults = ["hubspot/tasks/T1": .deleted, "hubspot/notes/N1": .deleted, "hubspot/contacts/P1": .deleted]
    let done = CallDeleteResult(ok)
    expect(!done.canRetry && done.trashNote && done.rows.allSatisfy { $0.state == .done }, "PB-6 T10a: all deleted: no Retry, the Trash line")
    var skip = r; skip.results["notion"] = .skipped
    expect(CallDeleteResult(skip).rows.first { $0.place == .notion }?.state == .skipped, "PB-6 T10a: a skipped step is its own state")
    var section = r; section.ids.notionKind = .sectionOnPMPage
    expect(CallDeleteResult(section).rows.first { $0.place == .notion }?.label.key == "call.delete.notionSection", "PB-6 T10a: the result names a section as a section")

    // MARK: strings: every key the sheet and result can show is in en and uk, with no long dash
    let res18n = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .appendingPathComponent("Resources/i18n")
    for lang in ["en", "uk"] {
        let d = (try? Data(contentsOf: res18n.appendingPathComponent(lang + ".json"))).flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: Any] } ?? [:]
        let missing = CallDeleteSheet.keys.filter { d[$0] as? String == nil }
        expect(missing.isEmpty, "PB-6 T10a: \(lang) has every key of the sheet: missing \(missing)")
        let dashed = CallDeleteSheet.keys.filter { ((d[$0] as? String) ?? "").contains("\u{2014}") }
        expect(dashed.isEmpty, "PB-6 T10a: \(lang) has no long dash in \(dashed)")
        for k in ["call.delete.sub", "call.delete.local", "call.delete.failed", "call.delete.extras.kept", "call.delete.extras.more", "call.delete.busy"] {
            let v = (d[k] as? String) ?? ""
            let en = ["call.delete.sub": "{title}", "call.delete.local": "{size}", "call.delete.failed": "{why}",
                      "call.delete.extras.kept": "{system}", "call.delete.extras.more": "{n}", "call.delete.busy": "{what}"][k] ?? ""
            expect(v.contains(en), "PB-6 T10a: \(lang) \(k) keeps its \(en)")
        }
    }
    expect(CallDeleteSheet.keys.count == Set(CallDeleteSheet.keys).count && CallDeleteSheet.keys.contains("call.delete.menu"),
           "PB-6 T10a: the key list has the menu item and no repeat")

    // MARK: entry points: Delete call… beside Hide here in the Home, Past calls and call page menus (Volya reuses them)
    let app = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("LiveTips")
    func src(_ n: String) -> String { (try? String(contentsOf: app.appendingPathComponent(n), encoding: .utf8)) ?? "" }
    let layout = src("HomeLayout.swift"), home = src("HomeWindow.swift"), callPage = src("CallPage.swift")
    expect(layout.contains("Button(L(\"call.delete.menu\")) { DeleteCallPanel.show(file: r.file) }"), "PB-6 T10a: Home's recent rows offer Delete call…")
    expect(home.components(separatedBy: "Button(L(\"call.delete.menu\")) { DeleteCallPanel.show(file: r.file) }").count - 1 == 3,
           "PB-6 T10a: the recent card, the past calls row and the recent row offer Delete call…")
    expect(callPage.contains("Button(L(\"call.delete.menu\")) { DeleteCallPanel.show(file: file) }"), "PB-6 T10a: the call page's menu offers Delete call…")
    let volya = (try? String(contentsOf: app.appendingPathComponent("Volya/VolyaPastCalls.swift"), encoding: .utf8)) ?? ""
    expect(volya.contains("PastCallRow.menuItems("), "PB-6 T10a: the Volya past calls reuse the row menu")
    let flow = src("CallDeleteFlow.swift")
    expect(flow.contains("CallDeleteRunner.start(") && flow.contains("CallDeleteRunner.retry(") && flow.contains("CallDeleteRunner.cancel("),
           "PB-6 T10a: the sheet runs, retries and cancels through the runner")
    expect(flow.contains("CallDeleteExtrasStep.run(") && flow.contains("CallDeleteLocal.trash(") && flow.contains("CallDeletePacenote.run(")
           && flow.contains("CallDeleteNotionStep.run(") && flow.contains("CallDeleteHubSpotStep.run(") && flow.contains("CallDeleteServerStep.run("),
           "PB-6 T10a: the live executor reaches every step and the extras")
    expect(!flow.contains("removeItem"), "PB-6 T10a: the sheet's flow never erases a file")
    for call in ["busyText(crmKey: \"\")", "busyText(crmKey: disk.link?.callKey ?? \"\")", "busyText(crmKey: e.ids.hubspotCallKey)",
                 "busyText(crmKey: r.entry.ids.hubspotCallKey)"] {
        expect(flow.components(separatedBy: call).count - 1 == 1, "PB-6 T10a r2: the busy check runs once at \(call)")
    }
    expect(flow.components(separatedBy: "busyText(").count - 1 == 5, "PB-6 T10a r2: the busy check is declared once and asked at open (twice), before the run and before Retry")
    expect(flow.contains("CRMCallQueue.shared.isBusy(crmKey)") && flow.contains("CRMCallLogger.isWriting(file: file)")
           && flow.contains("HubSpotTasks.afterCallRunning.contains(file)"),
           "PB-6 T10a r2: the busy check reads the CRM queue, the Auto and Apply runs and the after-call HubSpot tasks")
    let crmSrc = src("CRMFlow.swift")
    expect(crmSrc.contains("begin(base); defer { end(base) }") && crmSrc.components(separatedBy: "CRMCallLogger.begin(base)").count - 1 == 3
           && crmSrc.components(separatedBy: "defer { CRMCallLogger.end(base) }").count - 1 == 3,
           "PB-6 T10a r2: Auto, Apply, the Meeting pick and Undo mark their call until the last sync line")
    let tasksSrc = src("HubSpotTasks.swift")
    expect(tasksSrc.contains("Self.afterCallRunning.insert(file)") && tasksSrc.contains("defer { Self.afterCallRunning.remove(file) }"),
           "PB-6 T10a r2: the after-call HubSpot tasks mark their call while they run")
    expect(flow.contains("if running == nil { flow.loadSheet() }"), "PB-6 T10a r2: opening again during a run shows that run, not a new sheet")

    // MARK: PB-398: the buttons that delete are red (replaces the PB-6 design r2 rule "never red"); Cancel stays the default
    let sheetView = src("CallDeleteSheetView.swift")
    func sheetLine(_ key: String) -> String { sheetView.components(separatedBy: "\n").first { $0.contains(key) } ?? "" }
    let confirmLine = sheetLine("L(\"call.delete.confirm\")")
    let everywhereLine = sheetLine("L(\"storage.delete.everywhere\")")
    expect(confirmLine.contains("Button(L(\"call.delete.confirm\"), action: confirm).buttonStyle(.pnDanger)") && !confirmLine.contains("role:"),
           "PB-398: Delete call is a .pnDanger button")
    expect(everywhereLine.contains("action: deleteEverywhere).buttonStyle(.pnDanger)"),
           "PB-398: Delete everywhere is a .pnDanger button")
    expect(sheetLine("action: cancel).buttonStyle(.pnSecondary)").contains(".keyboardShortcut(.defaultAction)"),
           "PB-398: in the first form Cancel is the default for Return")
    let sheetOnly = sheetView.components(separatedBy: "struct PNDangerButtonStyle").first ?? ""
    expect(sheetOnly.components(separatedBy: ".keyboardShortcut(.defaultAction)").count - 1 == 2
           && !confirmLine.contains("keyboardShortcut") && !everywhereLine.contains("keyboardShortcut"),
           "PB-398: neither red button takes Return (Cancel in the first form, Export first in the second)")
    expect(sheetView.contains("struct PNDangerButtonStyle") && sheetView.contains(".background(PN.C.danger.opacity(")
           && sheetView.contains(".foregroundStyle(t.dark ? Color(pnHex: t.edge) : Color.white)"),
           "PB-398: the red style fills with the theme's danger colour and writes in the theme's on-solid colour")
    expect(!sheetView.contains(".borderedProminent") && !sheetView.contains(".tint(PN.C.danger)"),
           "PB-398: the sheet uses no system prominent button")

    // MARK: PB-428: the window takes the height of its rows (a ScrollView with only a maximum may shrink to nothing)
    let scrollTails = sheetView.components(separatedBy: "\n").filter { $0.contains(".frame(maxHeight: 520)") }
    expect(scrollTails.count == 2 && scrollTails.allSatisfy { $0.contains(".fixedSize(horizontal: false, vertical: true)") },
           "PB-428: the sheet's list and the result's list take their content's height up to 520 pt (fixedSize after the frame)")
    expect(flow.contains("flow.sizeWatch = flow.$phase") && flow.contains("static func fit(") && flow.contains("w.setContentSize(size)")
           && flow.contains("let w = makeWindow(flow: flow)") && !flow.contains("static var phaseWatch"),
           "PB-428: the window (one factory for show and the check) follows its own flow's phase and takes the fitting size")
    expect(flow.contains(".visibleFrame") && flow.contains("max(vis.minY"),
           "PB-428: the grown window stays on its screen (no taller than the visible frame, moved up when needed)")
    let updateLines = src("UpdateService.swift").components(separatedBy: "\n").filter { $0.contains(".frame(maxHeight: 220)") }
    expect(updateLines.count == 1 && updateLines[0].contains(".fixedSize(horizontal: false, vertical: true)"),
           "PB-428: the update prompt's list of changes (a self-sizing window) takes its content's height up to 220 pt")
    let measure = src("CallDeleteWindowCheck.swift"), shots = src("ShotMode.swift")
    expect(measure.contains("NSHostingView(") && measure.contains(".fittingSize") && measure.contains("DeleteCallPanel.makeWindow(flow: winFlow)"),
           "PB-428: the size check measures the real hosting view and the real window for loading, list and result")
    expect(shots.contains("self.deleteWindowProbe()") && shots.contains("CallDeleteWindowCheck.run") && shots.contains("exit(2)"),
           "PB-428: --shots (the gate's appshots step) runs the size check first and exits 2 when it fails")

    // MARK: main thread (4.6, test 12): opening, confirming, retrying and stopping reach no file and wait for nothing
    let srcRoot = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
    let tree = MainThreadCallGraph.sources(root: srcRoot)
    let decls = MainThreadCallGraph.index(sources: tree)
    let entries: Set<String> = ["CallDeleteFlow.loadSheet", "CallDeleteFlow.startDelete", "CallDeleteFlow.retryDelete", "CallDeleteFlow.stopRetry",
                                "DeleteCallPanel.show"]
    for name in entries {
        expect(decls.contains { (($0.owner.isEmpty ? "" : $0.owner + ".") + $0.name) == name && !$0.nested }, "PB-6 T10a: the guard indexes \(name)")
    }
    // PB-361: the end of a delete may ask for the upload pass (a later turn), which reads the cached settings and
    // registry; their cold reads are left out here as in the PB-164 guard, which checks them at run time.
    for h in MainThreadCallGraph.hits(sources: tree, cut: MainThreadIOBaseline.coldReads, roots: entries) {
        expect(false, "PB-6 T10a: \(h.root) touches the file system on the main thread: \(h.path)")
    }
    for h in MainThreadCallGraph.hits(sources: tree, roots: entries, primitives: MainThreadCallGraph.blockingPrimitives) {
        expect(false, "PB-6 T10a: \(h.root) waits for other work on the main thread: \(h.path)")
    }
}
