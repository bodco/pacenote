import Foundation
import LiveTipsCore

// PB-122 (SX3) app-T11: the CoreChecks of the team notes and the project search UI (spec 1A.6, 5.4).
func sx3CheckT11() async {
    let T = TeamCalls.self

    // failing first: the M1 note shows when a member keeps the project in M1, and not otherwise
    expect(SX3TeamNotes.searchNote(m1Note: true, flagOn: true) == "search.team.m1Note", "SX3 T11: m1_note true shows the search footer")
    expect(SX3TeamNotes.searchNote(m1Note: false, flagOn: true) == nil, "SX3 T11: m1_note false shows no footer")
    expect(SX3TeamNotes.searchNote(m1Note: true, flagOn: false) == nil, "SX3 T11: nothing shows while the flag is off")
    expect(SX3TeamNotes.listNote(flagOn: true, person: "u-emily", allowLocalOnly: true) == "team.list.m1Note"
           && SX3TeamNotes.listNote(flagOn: false, person: "u-emily", allowLocalOnly: true) == nil, "SX3 T11: the list note follows the flag")
    expect(SX3TeamNotes.listNote(flagOn: true, person: "", allowLocalOnly: true) == nil,
           "SX3 T11: no list note with Everyone chosen (the note speaks of this person)")
    expect(SX3TeamNotes.listNote(flagOn: true, person: "u-emily", allowLocalOnly: false) == nil,
           "SX3 T11: no list note where the organization forbids M1 (allow_local_only false)")
    // the policy of the chosen organization from GET /v1/me
    let me = #"{"user":{"email":"mike@example.com"},"organizations":[{"id":"o1","policy":{"allow_local_only":false}},{"id":"o2","policy":{}},{"id":"o3"}]}"#
    expect(!T.storagePolicy(me: Data(me.utf8), org: "o1").allowLocalOnly && T.storagePolicy(me: Data(me.utf8), org: "o2").allowLocalOnly
           && T.storagePolicy(me: Data(me.utf8), org: "o3").allowLocalOnly && T.storagePolicy(me: Data(me.utf8), org: "o9").allowLocalOnly
           && T.storagePolicy(me: Data("x".utf8), org: "o1").allowLocalOnly, "SX3 T11: allow_local_only is read per organization, unknown keeps M1 allowed")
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

    // the period: the request has none, so the merge keeps only the calls said in it (both ends included)
    let dated = #"{"hits":[{"call_id":"in","owner":{"user_id":"u-mike"},"said_at":"2026-12-05T10:00:00Z"},{"call_id":"old","owner":{"user_id":"u-mike"},"said_at":"2026-10-01T10:00:00Z"},{"call_id":"edge","owner":{"user_id":"u-mike"},"said_at":"2026-12-01T00:00:00Z"},{"call_id":"late","owner":{"user_id":"u-mike"}},{"call_id":"late","owner":{"user_id":"u-mike"},"said_at":"2026-12-06T10:00:00Z"},{"call_id":"none","owner":{"user_id":"u-mike"}}],"m1_note":false}"#
    if let d = T.projectSearch(Data(dated.utf8), projectID: "p", projectName: ""), let from = T.date("2026-12-01T00:00:00Z"), let to = T.date("2026-12-07T00:00:00Z") {
        expect(d.hits.first { $0.call.id == "late" }?.call.start != nil, "SX3 T11: a call takes the date of a later hit when its first hit has none")
        let ids = T.mergeProjectSearch([d], person: "", from: from, to: to).hits.map(\.call.id)
        expect(ids == ["in", "edge", "late", "none"], "SX3 T11: the period keeps the calls in it and its first moment, a call outside goes, an undated call stays")
        expect(T.mergeProjectSearch([d], person: "", from: from, to: from).hits.map(\.call.id) == ["edge", "none"], "SX3 T11: the end of the period is included")
        expect(T.mergeProjectSearch([d], person: "").hits.count == 5, "SX3 T11: no period keeps every call")
        // across pages and projects a call has one date: an undated copy does not bring back a call said outside
        func one(_ id: String, _ at: String?) -> TeamCalls.ProjectSearch {
            let when = at.map { #","said_at":"\#($0)""# } ?? ""
            return T.projectSearch(Data(#"{"hits":[{"call_id":"\#(id)","owner":{"user_id":"u-mike"}\#(when)}]}"#.utf8), projectID: "p", projectName: "")
                ?? TeamCalls.ProjectSearch(hits: [], m1Note: false)
        }
        expect(T.mergeProjectSearch([one("old", "2026-10-01T10:00:00Z"), one("old", nil)], person: "", from: from, to: to).hits.isEmpty,
               "SX3 T11: a call said outside the period stays out when a later page has it undated")
        let x = T.mergeProjectSearch([one("x", nil), one("x", "2026-12-03T10:00:00Z")], person: "", from: from, to: to).hits
        expect(x.map(\.call.id) == ["x"] && x.first?.call.start != nil, "SX3 T11: an undated first copy takes the date of a later page")
    } else { expect(false, "SX3 T11: the dated answer parses") }
    expect(T.projectSearchPages > 1, "SX3 T11: the search follows later pages (the period is applied after the answer)")

    // the old path stays for the flag off (the production server has no /v1/search yet)
    expect(T.searchPath(org: "o1", q: "x y", filter: T.Filter(from: Date(), to: Date())).hasPrefix("/v1/team/search?"), "SX3 T11: the old search path is kept")

    // the views go through the same functions (app code, so the source is pinned)
    let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    func src(_ f: String) -> String { (try? String(contentsOf: root.appendingPathComponent("LiveTips/\(f)"), encoding: .utf8)) ?? "" }
    let tab = src("TeamTab.swift")
    expect(tab.contains("if sx3On, !(project.isEmpty && projects.isEmpty) { await runProjectSearch(t0); return }"), "SX3 T11: the search uses POST /v1/search with the flag on only")
    expect(tab.contains("SX3TeamNotes.searchNote(m1Note: store.m1Note") && tab.contains("SX3TeamNotes.listNote("), "SX3 T11: the team tab mounts the search and list notes")
    expect(tab.contains("listNote(flagOn: sx3Config, person: store.person, allowLocalOnly: store.storagePolicy.allowLocalOnly)"),
           "SX3 T11: the list note gets the chosen person and the organization policy")
    expect(tab.contains("mergeProjectSearch(parts, person: person, from: f.from, to: f.to)") && tab.contains("projectSearchBody(project: p.id, q: query, cursor: cursor)"),
           "SX3 T11: the search applies the chosen period and follows the cursor")
    expect(src("CallPage.swift").contains("SX3CallNote(file: file)"), "SX3 T11: the call page mounts the M1 note")
}
