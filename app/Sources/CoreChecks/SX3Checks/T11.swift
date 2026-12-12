import Foundation
import LiveTipsCore

// PB-122 (SX3) app-T11: the CoreChecks of the team notes and the project search UI (spec 1A.6, 5.4).
func sx3CheckT11() async {
    let T = TeamCalls.self

    // failing first: the M1 note shows when a member keeps the project in M1, and not otherwise
    expect(SX3TeamNotes.searchNote(m1Note: true, flagOn: true) == "search.team.m1Note", "SX3 T11: m1_note true shows the search footer")
    expect(SX3TeamNotes.searchNote(m1Note: false, flagOn: true) == nil, "SX3 T11: m1_note false shows no footer")
    expect(SX3TeamNotes.searchNote(m1Note: true, flagOn: false) == nil, "SX3 T11: nothing shows while the flag is off")
    expect(SX3TeamNotes.listNote(flagOn: true) == "team.list.m1Note" && SX3TeamNotes.listNote(flagOn: false) == nil,
           "SX3 T11: the list note follows the flag")
    expect(SX3TeamNotes.callNote(mode: .local, linkedToOrg: true, flagOn: true) == "storage.m1.teamNote"
           && SX3TeamNotes.callNote(mode: .server, linkedToOrg: true, flagOn: true) == nil
           && SX3TeamNotes.callNote(mode: .serverCopy, linkedToOrg: true, flagOn: true) == nil
           && SX3TeamNotes.callNote(mode: .local, linkedToOrg: false, flagOn: true) == nil
           && SX3TeamNotes.callNote(mode: .local, linkedToOrg: true, flagOn: false) == nil, "SX3 T11: the call note is M1 on an organization project only")

    // the notes never name the member: no placeholder in the texts
    let dir = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent().appendingPathComponent("Resources/i18n")
    for l in ["en", "uk"] {
        let o = (try? Data(contentsOf: dir.appendingPathComponent("\(l).json"))).flatMap { (try? JSONSerialization.jsonObject(with: $0)) as? [String: Any] } ?? [:]
        for k in [SX3TeamNotes.searchKey, SX3TeamNotes.listKey, SX3TeamNotes.callKey] {
            let s = (o[k] as? String) ?? ""
            expect(!s.isEmpty && !s.contains("{"), "SX3 T11: \(l) \(k) exists and has no placeholder (no member name)")
        }
    }

    // POST /v1/search: the body and the answer (shape of the contract SearchRequest and SearchResponse)
    let body = (try? JSONSerialization.jsonObject(with: T.projectSearchBody(project: "p-1", q: "  budget Q1 ", limit: 500))) as? [String: Any] ?? [:]
    expect(T.projectSearchPath == "/v1/search" && body["project_id"] as? String == "p-1" && body["query"] as? String == "budget Q1"
           && body["limit"] as? Int == 50 && body["org_id"] == nil && body["cursor"] == nil, "SX3 T11: the request carries the project and the words only")
    let long = (try? JSONSerialization.jsonObject(with: T.projectSearchBody(project: "p-1", q: String(repeating: "a", count: 900)))) as? [String: Any] ?? [:]
    expect((long["query"] as? String)?.count == 500, "SX3 T11: the query is cut to the contract limit of 500 characters")
    let answer = #"{"hits":[{"object_id":"o1","call_id":"c1","kind":"transcript","owner":{"user_id":"u-emily","name":"Emily"},"snippet":"the budget","rank":0.9,"said_at":"2026-12-01T10:00:00Z"},{"object_id":"o2","call_id":"c1","kind":"notes","owner":{"user_id":"u-emily","name":"Emily"},"snippet":"budget notes","rank":0.5},{"object_id":"o3","call_id":null,"kind":"project_file","owner":{"user_id":"u-mike","name":"Mike"},"snippet":"file","rank":0.4},{"object_id":"o4","call_id":"c2","kind":"notes","owner":{"user_id":"u-mike","name":"Mike"},"snippet":"plan","rank":0.3}],"next_cursor":"n1","m1_note":true}"#
    let r = T.projectSearch(Data(answer.utf8), projectID: "p-1", projectName: "Orbit")
    expect(r?.m1Note == true && r?.next == "n1", "SX3 T11: m1_note and the cursor are read")
    expect(r?.hits.map(\.call.id) == ["c1", "c2"], "SX3 T11: a hit with no call is left out, one row per call")
    expect(r?.hits.first?.snippet == "the budget" && r?.hits.first?.call.ownerName == "Emily" && r?.hits.first?.call.projectName == "Orbit",
           "SX3 T11: the row keeps the best snippet, the owner and the project")
    expect(T.projectSearch(Data(#"{"hits":[],"m1_note":false}"#.utf8), projectID: "p", projectName: "")?.m1Note == false
           && T.projectSearch(Data("[]".utf8), projectID: "p", projectName: "") == nil, "SX3 T11: an empty answer parses, a wrong shape does not")
    if let r {
        let both = T.mergeProjectSearch([r, r], person: "")
        expect(both.hits.count == 2, "SX3 T11: a call found in two projects is listed once")
        expect(T.mergeProjectSearch([r], person: "u-mike").hits.map(\.call.id) == ["c2"], "SX3 T11: the person filter keeps that person's hits")
        let quiet = T.ProjectSearch(hits: [], next: nil, m1Note: false)
        expect(T.mergeProjectSearch([quiet, r], person: "").m1Note && !T.mergeProjectSearch([quiet], person: "").m1Note,
               "SX3 T11: the note shows when any searched project has it")
    }

    // the old path stays for the flag off (the production server has no /v1/search yet)
    expect(T.searchPath(org: "o1", q: "x y", filter: T.Filter(from: Date(), to: Date())).hasPrefix("/v1/team/search?"), "SX3 T11: the old search path is kept")

    // the views go through the same functions (app code, so the source is pinned)
    let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    func src(_ f: String) -> String { (try? String(contentsOf: root.appendingPathComponent("LiveTips/\(f)"), encoding: .utf8)) ?? "" }
    let tab = src("TeamTab.swift")
    expect(tab.contains("if sx3On, !(project.isEmpty && projects.isEmpty) { await runProjectSearch(t0); return }"), "SX3 T11: the search uses POST /v1/search with the flag on only")
    expect(tab.contains("SX3TeamNotes.searchNote(m1Note: store.m1Note") && tab.contains("SX3TeamNotes.listNote("), "SX3 T11: the team tab mounts the search and list notes")
    expect(src("CallPage.swift").contains("SX3CallNote(file: file)"), "SX3 T11: the call page mounts the M1 note")
}
