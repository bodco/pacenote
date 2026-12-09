import Foundation
import LiveTipsCore

/// PB-6 T7a: the Notion place of "Delete call…" (spec docs/specs/PB-6-delete-call-everywhere.md, 4.4 Notion; test 6,
/// execution part): an own page is read, then archived; a page in trash is already gone; a 404 is failed with the
/// no-access reason and Retry, never already gone; a section sends only block DELETEs and sub-page archives, never a
/// write to the page itself; an unconfirmed page sends nothing; the link is cleared on the record after the step.
func callDeleteNotionPlacePB6() {
    let page = "0123456789abcdef0123456789abcdef"
    let dashedPage = "01234567-89ab-cdef-0123-456789abcdef"
    let other = "11111111111111111111111111111111"
    let b1 = "22222222222222222222222222222222", b2 = "33333333333333333333333333333333"
    let foot = "44444444444444444444444444444444", sub = "55555555555555555555555555555555"
    let legacy = "66666666666666666666666666666666"
    let url = "https://www.notion.so/Weekly-sync-with-Mike-" + page

    /// Notion as a table of answers by "METHOD path"; every request is logged. A request with no answer is offline.
    final class FakeNotion: NotionDeleteTransport {
        var answers: [String: NotionReply] = [:]
        var log: [(method: String, path: String, body: [String: Any]?)] = []
        func send(_ method: String, _ path: String, _ body: [String: Any]?) -> NotionReply {
            log.append((method, path, body))
            return answers[method + " " + path] ?? .transport("The Internet connection appears to be offline.")
        }
        var lines: [String] { log.map { $0.method + " " + $0.path } }
        var writes: [String] { log.filter { $0.method != "GET" }.map { $0.method + " " + $0.path } }
    }
    func live(_ id: String, parent: String? = nil) -> NotionReply {
        var o: [String: Any] = ["object": "page", "id": id, "in_trash": false, "archived": false]
        if let parent { o["parent"] = ["type": "page_id", "page_id": parent] }
        return .ok(o)
    }
    func trashed(_ id: String, key: String = "in_trash") -> NotionReply { .ok(["object": "page", "id": id, key: true]) }

    var own = DeleteIDs(); own.notionPageID = page; own.notionKind = .ownPage

    // own page, live: GET, then PATCH in_trash on that page only
    var n = FakeNotion()
    n.answers = ["GET /pages/\(page)": live(page), "PATCH /pages/\(page)": .ok(["id": page, "in_trash": true])]
    var r = CallDeleteNotion.run(ids: own, transport: n)
    expect(r == .deleted && n.lines == ["GET /pages/\(page)", "PATCH /pages/\(page)"],
           "PB-6 T7a: an own page is read, then archived: \(r) \(n.lines)")
    expect((n.log.last?.body?["in_trash"] as? Bool) == true && n.log.last?.body?.count == 1,
           "PB-6 T7a: the archive sends only in_trash true")

    // own page already in Notion's trash (in_trash, or the older archived): already gone, nothing written
    for key in ["in_trash", "archived"] {
        n = FakeNotion(); n.answers = ["GET /pages/\(page)": trashed(page, key: key)]
        r = CallDeleteNotion.run(ids: own, transport: n)
        expect(r == .alreadyGone && n.writes.isEmpty, "PB-6 T7a: a page with \(key) is already gone and gets no PATCH: \(r) \(n.lines)")
    }

    // a 404 is failed with the no-access reason, never already gone (an integration that lost access gets 404 too)
    n = FakeNotion(); n.answers = ["GET /pages/\(page)": .http(404, "Could not find page with ID: \(dashedPage).")]
    r = CallDeleteNotion.run(ids: own, transport: n)
    expect(r == .failed(CallDeleteNotion.noAccess) && n.writes.isEmpty, "PB-6 T7a: GET 404 is failed (no access), no PATCH: \(r)")
    n = FakeNotion(); n.answers = ["GET /pages/\(page)": live(page), "PATCH /pages/\(page)": .http(404, "object_not_found")]
    r = CallDeleteNotion.run(ids: own, transport: n)
    expect(r == .failed(CallDeleteNotion.noAccess), "PB-6 T7a: PATCH 404 is failed (no access), not already gone: \(r)")
    // a 403 and other errors carry Notion's text; offline is failed with the error's text; nothing is written
    n = FakeNotion(); n.answers = ["GET /pages/\(page)": .http(403, "Insufficient permissions for this endpoint.")]
    r = CallDeleteNotion.run(ids: own, transport: n)
    expect(r == .failed("Insufficient permissions for this endpoint.") && n.writes.isEmpty, "PB-6 T7a: a 403 is failed with Notion's text: \(r)")
    n = FakeNotion(); n.answers = ["GET /pages/\(page)": .http(500, "")]
    r = CallDeleteNotion.run(ids: own, transport: n)
    expect(r == .failed("HTTP 500") && n.writes.isEmpty, "PB-6 T7a: an error with no text says its status: \(r)")
    n = FakeNotion()
    r = CallDeleteNotion.run(ids: own, transport: n)
    expect(r == .failed("The Internet connection appears to be offline.") && n.writes.isEmpty, "PB-6 T7a: offline is failed, no PATCH: \(r)")
    // an answer that is not a page is never read as gone
    n = FakeNotion(); n.answers = ["GET /pages/\(page)": .ok([:])]
    r = CallDeleteNotion.run(ids: own, transport: n)
    expect(r == .failed(CallDeleteNotion.badAnswer) && n.writes.isEmpty, "PB-6 T7a: a body without an id is failed, not gone: \(r)")

    // unconfirmed, no kind, no id or an id that is not a Notion id: nothing is sent
    var unconf = own; unconf.notionKind = .unconfirmed
    var noKind = own; noKind.notionKind = nil
    var noID = own; noID.notionPageID = ""
    var badID = own; badID.notionPageID = "../users/me"
    for (ids, why, label) in [(unconf, CallDeleteNotion.unconfirmed, "unconfirmed"), (noKind, CallDeleteNotion.unconfirmed, "no kind"),
                              (noID, CallDeleteNotion.noIDs, "no page id"), (badID, CallDeleteNotion.noIDs, "a path for an id")] {
        n = FakeNotion()
        r = CallDeleteNotion.run(ids: ids, transport: n)
        expect(r == .failed(why) && n.log.isEmpty, "PB-6 T7a: \(label) sends nothing: \(r) \(n.lines)")
    }

    // a section on the PM's page: only Pacenote's blocks are deleted and its sub-page archived; the page is never
    // written; a block in trash is gone; dashed ids from the record work
    var sec = DeleteIDs(); sec.notionPageID = page; sec.notionKind = .sectionOnPMPage
    sec.notionBlockIDs = [b1, b2, foot]; sec.notionSubpageIDs = [sub]
    n = FakeNotion()
    n.answers = ["GET /blocks/\(b1)": live(b1, parent: dashedPage), "DELETE /blocks/\(b1)": .ok(["id": b1, "in_trash": true]),
                 "GET /blocks/\(b2)": trashed(b2),
                 "GET /blocks/\(foot)": live(foot, parent: page), "DELETE /blocks/\(foot)": .ok(["id": foot]),
                 "GET /pages/\(sub)": live(sub, parent: dashedPage), "PATCH /pages/\(sub)": .ok(["id": sub])]
    r = CallDeleteNotion.run(ids: sec, transport: n)
    expect(r == .deleted, "PB-6 T7a: a section is deleted: \(r) \(n.lines)")
    expect(n.writes == ["DELETE /blocks/\(b1)", "DELETE /blocks/\(foot)", "PATCH /pages/\(sub)"],
           "PB-6 T7a: a section sends only block DELETEs and the sub-page archive: \(n.writes)")
    expect(!n.lines.contains { $0.contains(page) }, "PB-6 T7a: a section never sends anything to the PM's page: \(n.lines)")
    expect((n.log.last?.body?["in_trash"] as? Bool) == true, "PB-6 T7a: the sub-page goes to Notion's trash")
    // every item already gone: already gone
    n = FakeNotion()
    n.answers = ["GET /blocks/\(b1)": trashed(b1), "GET /blocks/\(b2)": trashed(b2, key: "archived"),
                 "GET /blocks/\(foot)": trashed(foot), "GET /pages/\(sub)": trashed(sub)]
    r = CallDeleteNotion.run(ids: sec, transport: n)
    expect(r == .alreadyGone && n.writes.isEmpty, "PB-6 T7a: a section with every item in trash is already gone: \(r)")

    // a block or sub-page that is no longer on the call's page (moved, or a wrong id) is not touched; the rest goes
    n = FakeNotion()
    n.answers = ["GET /blocks/\(b1)": live(b1, parent: other), "GET /blocks/\(b2)": live(b2), "GET /blocks/\(foot)": trashed(foot),
                 "GET /pages/\(sub)": live(sub, parent: page), "PATCH /pages/\(sub)": .ok(["id": sub])]
    r = CallDeleteNotion.run(ids: sec, transport: n)
    expect(r == .failed(CallDeleteNotion.notOnPage) && n.writes == ["PATCH /pages/\(sub)"],
           "PB-6 T7a: items off the call's page (another parent, no parent) are failed and kept, the rest goes: \(r) \(n.writes)")
    // the page's own id in the lists is never written (a section never archives the PM's page)
    var tampered = sec; tampered.notionBlockIDs = [page]; tampered.notionSubpageIDs = [dashedPage]
    n = FakeNotion(); n.answers = ["GET /pages/\(page)": live(page, parent: page), "GET /blocks/\(page)": live(page, parent: page)]
    r = CallDeleteNotion.run(ids: tampered, transport: n)
    expect(r == .failed(CallDeleteNotion.notOnPage) && n.log.isEmpty, "PB-6 T7a: the page's own id in a section list sends nothing: \(r) \(n.lines)")
    // a section with no recorded ids sends nothing and is not called gone
    var empty = sec; empty.notionBlockIDs = []; empty.notionSubpageIDs = []
    n = FakeNotion()
    r = CallDeleteNotion.run(ids: empty, transport: n)
    expect(r == .failed(CallDeleteNotion.noIDs) && n.log.isEmpty, "PB-6 T7a: a section with no ids sends nothing: \(r)")

    // Retry after a partial section delete converges: the first run deletes b1, b2 fails; the second finds b1 in trash
    // and deletes b2; a third run finds everything gone
    var two = sec; two.notionBlockIDs = [b1, b2]; two.notionSubpageIDs = []
    n = FakeNotion()
    n.answers = ["GET /blocks/\(b1)": live(b1, parent: page), "DELETE /blocks/\(b1)": .ok(["id": b1]),
                 "GET /blocks/\(b2)": live(b2, parent: page), "DELETE /blocks/\(b2)": .http(502, "Bad gateway")]
    r = CallDeleteNotion.run(ids: two, transport: n)
    expect(r == .failed("Bad gateway") && n.writes == ["DELETE /blocks/\(b1)", "DELETE /blocks/\(b2)"],
           "PB-6 T7a: one failed block does not stop the next and fails the step: \(r) \(n.writes)")
    n.answers["GET /blocks/\(b1)"] = trashed(b1); n.answers["DELETE /blocks/\(b2)"] = .ok(["id": b2]); n.log = []
    r = CallDeleteNotion.run(ids: two, transport: n)
    expect(r == .deleted && n.writes == ["DELETE /blocks/\(b2)"], "PB-6 T7a: Retry deletes only what is left: \(r) \(n.writes)")
    n.answers["GET /blocks/\(b2)"] = trashed(b2); n.log = []
    r = CallDeleteNotion.run(ids: two, transport: n)
    expect(r == .alreadyGone && n.writes.isEmpty, "PB-6 T7a: a run after success is already gone: \(r)")

    // through the runner: a 404 leaves the place failed and pending in the ledger (Retry offered, Auto stays blocked);
    // once Notion answers again, Retry with the journal's ids deletes it and the ledger keeps it for good
    let fm = FileManager.default
    let dir = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("pb6-t7a-\(UUID().uuidString)")
    try? fm.createDirectory(at: dir, withIntermediateDirectories: true)
    defer { try? fm.removeItem(at: dir) }
    final class NotionExec: DeleteStepExecutor {
        let notion: FakeNotion
        init(_ n: FakeNotion) { notion = n }
        func run(_ place: DeletePlace, ids: DeleteIDs, callKey: String) -> DeleteStepResult {
            place == .notion ? CallDeleteNotion.run(ids: ids, transport: notion) : .skipped
        }
    }
    n = FakeNotion(); n.answers = ["GET /pages/\(page)": .http(404, "Could not find page")]
    let ex = NotionExec(n)
    let key = "2026-12-04-1000-weekly-sync"
    let entry = DeleteJournalEntry(callKey: key, project: "acme", title: "Weekly sync with Emily", plan: [.notion], ids: own)
    var ran: DeleteJournalEntry?
    let sem = DispatchSemaphore(value: 0)
    CallDeleteRunner.start(entry, dir: dir, executor: ex) { if case let .ran(e) = $0 { ran = e }; sem.signal() }
    sem.wait()
    var led = DeleteStore.readLedger(dir: dir)
    expect(ran?.result(.notion) == .failed(CallDeleteNotion.noAccess) && ran?.toRun == [.notion]
           && led?.row(key)?.mark(.notion)?.state == .pending, "PB-6 T7a: a 404 is a failed row with Retry, the place stays pending")
    n.answers = ["GET /pages/\(page)": live(page), "PATCH /pages/\(page)": .ok(["id": page])]; n.log = []
    CallDeleteRunner.retry(entryID: entry.id, dir: dir, executor: ex) { if case let .ran(e) = $0 { ran = e }; sem.signal() }
    sem.wait()
    led = DeleteStore.readLedger(dir: dir)
    expect(ran?.result(.notion) == .deleted && n.writes == ["PATCH /pages/\(page)"] && led?.isDeleted(key, .notion) == true
           && led?.row(key)?.mark(.notion)?.ids["notionPageID"] == page, "PB-6 T7a: Retry archives the page with the journal's id")

    // the journal ids, copied when the PM confirms: the page id of the url; block and sub-page ids for a section only,
    // and only from a record of the same page; `legacy` never
    let rec: [String: Any] = ["page_id": dashedPage, "ids": [b1, "33333333-3333-3333-3333-333333333333"], "footer": [foot],
                              "transcript_pages": [sub], "legacy": [legacy]]
    let s = CallDeleteNotion.journalIDs(DeleteIDs(), notionURL: url, kind: .sectionOnPMPage, blocksRecord: rec)
    expect(s.notionPageID == page && s.notionKind == .sectionOnPMPage && s.notionBlockIDs == [b1, b2, foot] && s.notionSubpageIDs == [sub],
           "PB-6 T7a: a section's journal has the page, its blocks, the footer and the sub-page: \(s)")
    expect(!s.notionBlockIDs.contains(legacy) && !s.notionSubpageIDs.contains(legacy), "PB-6 T7a: legacy blocks are never copied")
    let o = CallDeleteNotion.journalIDs(DeleteIDs(), notionURL: url, kind: .ownPage, blocksRecord: rec)
    expect(o.notionPageID == page && o.notionKind == .ownPage && o.notionBlockIDs.isEmpty && o.notionSubpageIDs.isEmpty,
           "PB-6 T7a: an own page's journal has the page only: \(o)")
    var otherRec = rec; otherRec["page_id"] = other
    let x = CallDeleteNotion.journalIDs(DeleteIDs(), notionURL: url, kind: .sectionOnPMPage, blocksRecord: otherRec)
    expect(x.notionBlockIDs.isEmpty && x.notionSubpageIDs.isEmpty, "PB-6 T7a: a record of another page gives no ids")
    let u = CallDeleteNotion.journalIDs(DeleteIDs(), notionURL: url, kind: .unconfirmed, blocksRecord: rec)
    expect(u.notionKind == .unconfirmed && u.notionBlockIDs.isEmpty, "PB-6 T7a: an unconfirmed page copies no block ids")
    var keep = DeleteIDs(); keep.hubspotCallID = "901"; keep.files = ["/Users/example/Calls/acme/live/a.md"]
    let k = CallDeleteNotion.journalIDs(keep, notionURL: url, kind: .ownPage, blocksRecord: nil)
    expect(k.hubspotCallID == "901" && k.files == keep.files, "PB-6 T7a: the other places' ids stay")
    let viaJournal = CallDeleteNotion.journalIDs(DeleteIDs(), notionURL: url, kind: .sectionOnPMPage, blocksRecord: rec)
    n = FakeNotion()
    n.answers = ["GET /blocks/\(b1)": trashed(b1), "GET /blocks/\(b2)": trashed(b2), "GET /blocks/\(foot)": trashed(foot), "GET /pages/\(sub)": trashed(sub)]
    expect(CallDeleteNotion.run(ids: viaJournal, transport: n) == .alreadyGone && !n.lines.contains { $0.contains(page) },
           "PB-6 T7a: the journal's section ids drive the step without touching the page")

    callDeleteNotionPlaceAppPB6()
}

/// The app side, read as source (CoreChecks does not link the app): the step's adapter sends through NotionAPI, refuses
/// on the main thread, and clears the record's link after a done step; the guard indexes it.
func callDeleteNotionPlaceAppPB6() {
    let app = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("LiveTips")
    func read(_ name: String) -> String { (try? String(contentsOf: app.appendingPathComponent(name), encoding: .utf8)) ?? "" }
    let step = read("CallDeleteNotionStep.swift")
    expect(step.contains("if Thread.isMainThread { return .failed(\"main thread\") }"), "PB-6 T7a: the Notion step refuses on the main thread")
    expect(step.contains("NotionAuth.ensureFresh") && step.contains("NotionAPI.call("), "PB-6 T7a: the step takes a fresh token and sends through NotionAPI")
    expect(step.contains("guard let token") && step.contains("return .failed(CallDeleteNotion.notConnected)"),
           "PB-6 T7a: no token is failed before any request")
    expect(step.contains("if r.isDone {") && step.contains("CallHistory.shared.clearNotion(key: callKey, pageID: ids.notionPageID)"),
           "PB-6 T7a: the record's Notion link is cleared after a deleted or already gone page only")
    let home = read("HomeData.swift")
    expect(home.contains("func clearNotion(key: String, pageID: String)")
           && home.contains("$0.notionURL = nil; $0.notionPageID = nil; $0.notionCreated = nil"),
           "PB-6 T7a: clearNotion drops the url, the page id and created together (the call page shows no Notion line)")

    let src = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
    let tree = MainThreadCallGraph.sources(root: src)
    let decls = MainThreadCallGraph.index(sources: tree)
    func label(_ d: MainThreadCallGraph.Decl) -> String { (d.owner.isEmpty ? "" : d.owner + ".") + d.name }
    for name in ["CallDeleteNotionStep.run", "CallDeleteNotion.run"] {
        expect(decls.contains { label($0) == name && !$0.nested }, "PB-6 T7a: the guard indexes \(name)")
    }
    for h in MainThreadCallGraph.hits(sources: tree, roots: ["CallDeleteNotionStep.run", "CallDeleteNotion.run"]) {
        expect(false, "PB-6 T7a: \(h.root) touches the file system on the main thread: \(h.path)")
    }
}
