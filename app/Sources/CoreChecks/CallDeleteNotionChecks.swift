import Foundation
import LiveTipsCore

/// PB-6 T3: the Notion page capture and `NotionKind` (spec docs/specs/PB-6-delete-call-everywhere.md, 4.4 Notion;
/// test 6, kind part: own page, section, unconfirmed; a `.notion.json` id does not make the row).
func callDeleteNotionKindPB6() {
    let hex = "0123456789abcdef0123456789abcdef"
    let dashed = "01234567-89AB-CDEF-0123-456789ABCDEF"
    let other = "11111111111111111111111111111111"
    let url = "https://www.notion.so/Weekly-sync-with-Mike-" + hex

    // ids: the 32 hex of a url or an id, dashes allowed, any case; the last one wins (as wrapup_notion.page_id_of)
    expect(CallDelete.notionID(url) == hex, "PB-6 T3: the page id of a Notion url")
    expect(CallDelete.notionID(dashed) == hex, "PB-6 T3: a dashed upper-case id is the same id")
    expect(CallDelete.notionID("https://www.notion.so/a-\(other)?p=\(hex)") == hex, "PB-6 T3: the last id in a url wins")
    expect(CallDelete.notionID("") == "" && CallDelete.notionID("https://www.notion.so/demo") == "", "PB-6 T3: no id, empty")

    // the wrapup_notion result line, parsed the way both callers get it (JSONSerialization: numbers and bools)
    func line(_ s: String) -> [String: Any] { ((try? JSONSerialization.jsonObject(with: Data(s.utf8))) as? [String: Any]) ?? [:] }
    let made = CallDelete.notionCapture(line(#"{"ok": true, "url": "\#(url)", "created": true, "page_id": "\#(dashed)"}"#))
    expect(made == NotionPageCapture(url: url, pageID: hex, created: true), "PB-6 T3: a created page gives url, id and created: \(String(describing: made))")
    let appended = CallDelete.notionCapture(line(#"{"ok": true, "url": "\#(url)", "created": false, "page_id": "\#(hex)", "notes": "ready"}"#))
    expect(appended?.created == false && appended?.pageID == hex, "PB-6 T3: an appended section gives created false")
    let noFields = CallDelete.notionCapture(line(#"{"ok": true, "url": "\#(url)"}"#))
    expect(noFields == NotionPageCapture(url: url, pageID: nil, created: nil), "PB-6 T3: a line without page_id and created keeps only the url")
    expect(CallDelete.notionCapture(line(#"{"ok": false, "url": null, "created": false, "error": "x"}"#)) == nil, "PB-6 T3: a failed write captures nothing")
    expect(CallDelete.notionCapture(line(#"{"ok": true, "url": null}"#)) == nil, "PB-6 T3: no url captures nothing")
    expect(CallDelete.notionCapture(line(#"{"ok": true, "url": "\#(url)", "created": 1, "page_id": "nope"}"#))?.pageID == nil,
           "PB-6 T3: a page_id that is not a Notion id is not kept")

    // the kind: truth table
    func kind(_ u: String, _ id: String?, _ c: Bool?, _ blocks: String?) -> NotionKind {
        CallDelete.notionKind(notionURL: u, pageID: id, created: c, blocksPageID: blocks)
    }
    expect(kind(url, hex, true, nil) == .ownPage, "PB-6 T3: created and the id matches the url: own page")
    expect(kind(url, hex, true, dashed) == .ownPage, "PB-6 T3: own page whatever the blocks file says")
    expect(kind(url, hex, false, dashed) == .sectionOnPMPage, "PB-6 T3: appended, blocks of the same page (dashed): section")
    expect(kind(url, hex, false, hex) == .sectionOnPMPage, "PB-6 T3: appended, blocks of the same page: section")
    expect(kind(url, hex, false, nil) == .unconfirmed, "PB-6 T3: appended with no blocks record: unconfirmed")
    expect(kind(url, hex, false, "") == .unconfirmed, "PB-6 T3: appended with an empty blocks id: unconfirmed")
    expect(kind(url, hex, false, other) == .unconfirmed, "PB-6 T3: appended, blocks of another page: unconfirmed")
    expect(kind(url, other, true, nil) == .unconfirmed, "PB-6 T3: created, but the id is not the url's: unconfirmed")
    expect(kind(url, other, false, other) == .unconfirmed, "PB-6 T3: section of a page that is not the url's: unconfirmed")
    expect(kind(url, nil, nil, hex) == .unconfirmed, "PB-6 T3: an old record (no id, no created) stays unconfirmed (D4)")
    expect(kind(url, nil, true, hex) == .unconfirmed, "PB-6 T3: created without a page id: unconfirmed")
    expect(kind(url, hex, nil, hex) == .unconfirmed, "PB-6 T3: a page id without created: unconfirmed")
    expect(kind("https://www.notion.so/demo", hex, true, nil) == .unconfirmed, "PB-6 T3: a url with no id: unconfirmed")
    expect(kind("", hex, true, nil) == .unconfirmed, "PB-6 T3: no url: unconfirmed")

    // a page Pacenote created stays its own when a later write of the same call appends to it (find_page finds it)
    expect(CallDelete.keepCreated(oldPageID: hex, oldCreated: true, pageID: hex, created: false) == true,
           "PB-6 T3: a rewrite of the page Pacenote created keeps created")
    expect(CallDelete.keepCreated(oldPageID: hex, oldCreated: true, pageID: other, created: false) == false,
           "PB-6 T3: another page that was appended to is not Pacenote's")
    expect(CallDelete.keepCreated(oldPageID: hex, oldCreated: false, pageID: hex, created: true) == true,
           "PB-6 T3: created true is taken")
    expect(CallDelete.keepCreated(oldPageID: hex, oldCreated: true, pageID: nil, created: nil) == nil,
           "PB-6 T3: a write that reports nothing clears created (never a stale true)")
    expect(CallDelete.keepCreated(oldPageID: nil, oldCreated: nil, pageID: hex, created: false) == false,
           "PB-6 T3: a first append is created false")

    // files: the blocks record is read with the existing reader; a `.notion.json` id never makes the row or the kind
    let dir = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("pb6-t3-\(UUID().uuidString)")
    try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
    defer { try? FileManager.default.removeItem(at: dir) }
    let transcript = dir.appendingPathComponent("2026-12-04-weekly-sync.md").path
    try? "# Weekly sync\n".write(toFile: transcript, atomically: true, encoding: .utf8)
    let links = #"{"decisions": {"ship the beta": {"id": "\#(dashed)", "url": "\#(url)"}}}"#
    try? links.write(toFile: CallLayout.sidecar(of: transcript, ".notion.json"), atomically: true, encoding: .utf8)
    func facts(notionURL: String, pageID: String?, created: Bool?) -> DeleteFacts {
        var f = DeleteFacts(); f.recordExists = true; f.notionConnected = true; f.notionURL = notionURL
        f.notionKind = CallDelete.notionKind(notionURL: notionURL, pageID: pageID, created: created,
                                             blocksPageID: ResumableCall.recordedPageID(transcript: transcript))
        return f
    }
    func notionRow(_ f: DeleteFacts) -> DeleteOption? { CallDelete.options(f).first { $0.place == .notion } }
    expect(notionRow(facts(notionURL: "", pageID: nil, created: nil)) == nil,
           "PB-6 T3: a page id only in .notion.json does not make the Notion row")
    expect(notionRow(facts(notionURL: url, pageID: nil, created: nil))?.kind == .unconfirmed,
           "PB-6 T3: a url whose id is only in .notion.json is unconfirmed")
    expect(notionRow(facts(notionURL: url, pageID: hex, created: false))?.kind == .unconfirmed,
           "PB-6 T3: appended with only .notion.json beside it: unconfirmed")
    try? #"{"page_id": "\#(dashed)", "ids": ["b1"], "transcript_pages": ["s1"]}"#
        .write(toFile: CallLayout.sidecar(of: transcript, ".notion-blocks.json"), atomically: true, encoding: .utf8)
    let section = notionRow(facts(notionURL: url, pageID: hex, created: false))
    expect(section?.kind == .sectionOnPMPage && section?.enabled == true, "PB-6 T3: appended with its blocks record: section, enabled")
    expect(notionRow(facts(notionURL: url, pageID: nil, created: nil))?.kind == .unconfirmed,
           "PB-6 T3: an old record with a blocks record is still unconfirmed (D4)")
    let own = notionRow(facts(notionURL: url, pageID: hex, created: true))
    expect(own?.kind == .ownPage && own?.enabled == true, "PB-6 T3: a created page is the call's own page, enabled")

    // both callers capture the fields; nothing else writes them (fill and Regenerate print created false for --page)
    let app = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("LiveTips")
    func read(_ name: String) -> String { (try? String(contentsOf: app.appendingPathComponent(name), encoding: .utf8)) ?? "" }
    let names = (try? FileManager.default.contentsOfDirectory(atPath: app.path).filter { $0.hasSuffix(".swift") }) ?? []
    expect(names.count > 10, "PB-6 T3: the app sources are readable for the caller scan")
    var capturing: [String] = []
    for n in names.sorted() {
        let s = read(n)
        let hits = s.components(separatedBy: "CallDelete.notionCapture(").count - 1
        if hits > 0 { capturing.append(n) }
    }
    expect(capturing == ["CallEngine.swift", "CallReassignUI.swift"], "PB-6 T3: both wrapup_notion callers capture the page: \(capturing)")
    for n in ["CallEngine.swift", "CallReassignUI.swift"] {
        expect(read(n).contains("CallHistory.shared.setNotion(file: file, capture:"), "PB-6 T3: \(n) stores the capture on the record")
    }
    let home = read("HomeData.swift")
    expect(home.contains("var notionPageID: String?") && home.contains("var notionCreated: Bool?"),
           "PB-6 T3: the record keeps the page id and created (optional: an older history.json decodes)")
    expect(home.contains("$0.notionPageID = pageID") && home.contains("CallDelete.keepCreated("),
           "PB-6 T3: setNotion writes all three fields every time, so a new url never keeps a stale created")
}
