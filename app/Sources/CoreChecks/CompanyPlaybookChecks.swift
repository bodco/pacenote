import Foundation
import LiveTipsCore

/// PB-118 (SX9) + PB-133: the Company playbook comes from the server (one per team organization) and is kept as text on
/// this Mac per organization; a mocked server checks the list, the downloads, the ETag and versions, deletions, a lost
/// access and that nothing is requested during a call.
private final class PlaybookServer {
    var items: [[String: Any]] = []
    var deleted: [[String: Any]] = []
    var files: [String: Data] = [:]
    var status = 200
    var down = false
    var requests: [String] = []
    var etag: String { "\"pb-" + items.map { "\($0["id"]!):\($0["version"]!)" }.sorted().joined(separator: "|") + "\"" }

    func get(_ path: String, _ ifNoneMatch: String?) async throws -> (Data, Int, String?) {
        requests.append(path)
        if down { throw URLError(.notConnectedToInternet) }
        if status != 200 { return (Data(), status, nil) }
        if path.hasSuffix("/playbook") {
            if ifNoneMatch == etag { return (Data(), 304, etag) }
            let body = try JSONSerialization.data(withJSONObject: ["items": items, "deleted": deleted, "etag": etag])
            return (body, 200, etag)
        }
        let id = (path as NSString).lastPathComponent
        guard let d = files[id] else { return (Data(), 404, nil) }
        return (d, 200, nil)
    }

    func put(_ id: String, _ name: String, _ v: Int, _ body: String, kind: String = "file", url: String = "") {
        items.removeAll { ($0["id"] as? String) == id }
        var i: [String: Any] = ["id": id, "kind": kind, "name": name, "version": v]
        if kind == "link" { i["url"] = url } else { files[id] = Data(body.utf8) }
        items.append(i)
    }
}

func companyPlaybookPB118() async {
    let P = CompanyPlaybook.self
    let fm = FileManager.default
    // keys and folders: one copy per organization, no path in a key
    expect(P.key(org: "0b5e-41_aa") == "0b5e-41_aa" && P.key(org: nil) == "" && P.key(org: "../../etc") == "etc"
           && P.key(org: "Ørg") == "rg", "PB-118: an organization id is its folder key, without a path")
    expect(P.dir(support: "/S", org: "o1") == "/S/company/o1" && P.dir(support: "/S", org: "o1") != P.dir(support: "/S", org: "o2"),
           "PB-118: one copy per organization")
    expect(P.manifestPath(support: "/S", org: "o1") == "/S/company/.sync/o1.json", "PB-118: the sync state outside the copy")
    let have: Set<String> = ["/S/company/o1"]
    let b = P.sidecarBlock(support: "/S", org: "o1", searchable: { have.contains($0) })
    expect((b?["dir"] as? String) == "/S/company/o1" && (b?["org"] as? String) == "o1", "PB-118: the call gets its organization's copy")
    expect(P.sidecarBlock(support: "/S", org: "o2", searchable: { have.contains($0) }) == nil
           && P.sidecarBlock(support: "/S", org: nil, searchable: { _ in true }) == nil, "PB-118: no copy or no organization, no block (no local folder)")
    // the call's organization (D36), offline the project's one, else the last known default
    let team = PacenoteServer.Org(id: "o1", name: "Acme", kind: "team", role: "member", plan: "team")
    let mine = PacenoteServer.Org(id: "o0", name: "Mike's workspace", kind: "personal", role: "owner", plan: "solo")
    let me = PacenoteServer.Me(email: "mike@example.com", name: "Mike", orgs: [mine, team], defaultOrgID: "o1")
    expect(P.org(me: me, homeOrg: "") == "o1" && P.org(me: me, homeOrg: "o1") == "o1", "PB-118: signed in, where the calls go")
    expect(P.org(me: nil, homeOrg: "o1", lastDefault: "o9") == "o1" && P.org(me: nil, homeOrg: "", lastDefault: "o1") == "o1"
           && P.org(me: nil, homeOrg: "") == nil, "PB-118: offline, the project's organization, else the last known default")
    expect(P.inside("/S/company/o1/x.md", "/S/company/o1") && !P.inside("/S/company/o10", "/S/company/o1"), "PB-118: inside the copy")
    // file names: readable, unique by id, never hidden
    let n1 = P.fileName(.init(id: "11111111-aaaa", kind: "file", name: "Pricing 2026.pdf", version: 1))
    let n2 = P.fileName(.init(id: "22222222-bbbb", kind: "file", name: "Pricing 2026.pdf", version: 1))
    expect(n1 == "Pricing 2026-11111111.md" && n1 != n2, "PB-118: one text copy per item (\(n1))")
    expect(!P.fileName(.init(id: "33333333", kind: "file", name: ".hidden.md", version: 1)).hasPrefix(".")
           && !P.fileName(.init(id: "44444444", kind: "file", name: "../a/b.txt", version: 1)).contains("/"), "PB-118: no hidden file, no path")
    expect(P.copyText(.init(id: "a", kind: "file", name: "Deck.pptx", version: 1), body: "<!-- pacenote-read {\"kind\":\"pptx\"} -->\nSlide 1") == "# Deck.pptx\n\nSlide 1\n",
           "PB-118: the reader's state line is dropped, a title added")
    expect(P.copyText(.init(id: "a", kind: "file", name: "Scan.pdf", version: 1), body: "<!-- pacenote-read {\"why\":\"image\"} -->\n") == nil,
           "PB-118: a file without text has no copy")
    expect(P.copyText(.init(id: "a", kind: "link", name: "Pricing page", version: 1, url: "https://example.com/pricing"), body: "")
           == "# Pricing page\n\nLink: https://example.com/pricing\n", "PB-118: a link is kept as its name and address, never opened")

    // sync against a mocked server
    let support = (NSTemporaryDirectory() as NSString).appendingPathComponent("pb118-" + UUID().uuidString)
    let org = "org-test-0001"
    let dir = P.dir(support: support, org: org)
    let srv = PlaybookServer()
    var inCall = false
    var converted: [String] = []
    func files() -> [String] { ((try? fm.contentsOfDirectory(atPath: dir)) ?? []).sorted() }
    func text(_ f: String) -> String { (try? String(contentsOfFile: (dir as NSString).appendingPathComponent(f), encoding: .utf8)) ?? "" }
    func run() async -> CompanyPlaybook.Outcome {
        await P.sync(org: org, support: support, get: srv.get, toText: { src, out in
            converted.append((src as NSString).pathExtension)
            let ok = fm.createFile(atPath: out, contents: Data(("<!-- pacenote-read {} -->\n" + ((try? String(contentsOfFile: src, encoding: .utf8)) ?? "")).utf8))
            try? fm.removeItem(atPath: src)
            return ok
        }, inCall: { inCall })
    }
    var r = CompanyPlaybook.Outcome.failed
    srv.put("aaaaaaaa-0001", "answers.md", 1, "## Rate\nOur rate is 120 USD per hour.")
    srv.put("bbbbbbbb-0002", "Case Acme.docx", 1, "Acme cut onboarding time by 30%.")
    srv.put("cccccccc-0003", "Site", 1, "", kind: "link", url: "https://example.com")
    // list and download
    r = await run(); expect(r == .updated, "PB-133: the first sync copies the playbook")
    expect(files() == ["Case Acme-bbbbbbbb.md", "Site-cccccccc.md", "answers-aaaaaaaa.md"], "PB-133: one text copy per item (\(files()))")
    expect(text("answers-aaaaaaaa.md").contains("120 USD") && text("Case Acme-bbbbbbbb.md") == "# Case Acme.docx\n\nAcme cut onboarding time by 30%.\n",
           "PB-133: a text file as it is, a Word file through the reader")
    expect(converted == ["docx"], "PB-133: only the non-text file goes through the reader, never the link (\(converted))")
    expect(srv.requests.filter { $0.hasSuffix("cccccccc-0003") }.isEmpty, "PB-133: a link is not downloaded or opened")
    expect(((try? fm.contentsOfDirectory(atPath: (support as NSString).appendingPathComponent("company/.sync"))) ?? []) == [org + ".json"],
           "PB-133: no download stays after the read")
    let m1 = P.manifest(support: support, org: org)
    expect(m1?.files == 3 && m1?.etag == srv.etag && m1?.synced != nil, "PB-133: the state keeps the list's ETag")
    // ETag: nothing changed, one request, 304
    srv.requests = []
    r = await run(); expect(r == .unchanged && srv.requests.count == 1, "PB-133: an unchanged list is a 304, nothing downloaded (\(srv.requests))")
    // a new version is downloaded again, the others are not
    srv.put("aaaaaaaa-0001", "answers.md", 2, "## Rate\nOur rate is 140 USD per hour.")
    srv.requests = []; converted = []
    r = await run(); expect(r == .updated && text("answers-aaaaaaaa.md").contains("140 USD"), "PB-133: a new version replaces the copy")
    expect(srv.requests.count == 2 && converted.isEmpty, "PB-133: only the changed item is downloaded (\(srv.requests))")
    // a rename (new version) moves the copy to the new name
    srv.put("bbbbbbbb-0002", "Case Globex.docx", 2, "Globex doubled its pipeline.")
    r = await run(); expect(r == .updated && files().contains("Case Globex-bbbbbbbb.md") && !files().contains("Case Acme-bbbbbbbb.md"),
           "PB-133: a renamed file leaves no old copy (\(files()))")
    // deleted on the server: a tombstone removes the copy
    srv.items.removeAll { ($0["id"] as? String) == "bbbbbbbb-0002" }
    srv.deleted = [["id": "bbbbbbbb-0002", "version": 3, "deleted_at": "2026-11-27T10:00:00Z"]]
    r = await run(); expect(r == .updated && files() == ["Site-cccccccc.md", "answers-aaaaaaaa.md"], "PB-133: a file deleted on the server is removed here (\(files()))")
    // a stray file in the copy is never searched
    fm.createFile(atPath: (dir as NSString).appendingPathComponent("stray.md"), contents: Data("x".utf8))
    srv.put("dddddddd-0004", "Services.txt", 1, "We build sales tooling.")
    r = await run(); expect(r == .updated && !files().contains("stray.md") && files().contains("Services-dddddddd.md"), "PB-133: only the server's items stay")
    // during a call: no request at all
    srv.put("dddddddd-0004", "Services.txt", 2, "We build sales and support tooling.")
    srv.requests = []; inCall = true
    r = await run(); expect(r == .stoppedForCall && srv.requests.isEmpty, "PB-133: no network during a call (\(srv.requests))")
    expect(text("Services-dddddddd.md").contains("sales tooling"), "PB-133: during a call the copy stays as it was")
    inCall = false
    r = await run(); expect(r == .updated && text("Services-dddddddd.md").contains("support tooling"), "PB-133: after the call the sync catches up")
    // a failed download is tried again: the list's ETag is not kept until every item is copied
    srv.put("eeeeeeee-0005", "Prices.txt", 1, "")
    srv.files["eeeeeeee-0005"] = nil
    r = await run(); expect(r == .failed && P.manifest(support: support, org: org)?.etag == "", "PB-133: a missing download keeps no ETag")
    srv.files["eeeeeeee-0005"] = Data("Prices: from 99 USD.".utf8)
    r = await run(); expect(r == .updated && files().contains("Prices-eeeeeeee.md"), "PB-133: the next sync gets it")
    // the reader cannot run (no engine yet): tried again, not counted as a file without text
    srv.put("ffffffff-0006", "Deck.pptx", 1, "Slides")
    let noReader = await P.sync(org: org, support: support, get: srv.get, toText: { src, _ in try? fm.removeItem(atPath: src); return false }, inCall: { false })
    expect(noReader == .failed && P.manifest(support: support, org: org)?.items["ffffffff-0006"] == nil, "PB-133: a reader that did not run is tried again")
    // a call that starts after the list request: no download is requested any more
    srv.put("aaaaaaaa-0001", "answers.md", 3, "## Rate\nOur rate is 150 USD per hour.")
    srv.requests = []
    let midCall = await P.sync(org: org, support: support, get: { path, tag in
        let r = try await srv.get(path, tag); inCall = true; return r
    }, toText: { _, _ in false }, inCall: { inCall })
    expect(midCall == .stoppedForCall && srv.requests.count == 1 && text("answers-aaaaaaaa.md").contains("140 USD"),
           "PB-133: a call that starts mid-sync stops it before any download (\(srv.requests))")
    inCall = false
    // a plan answer (403) is not a lost access: the copy stays
    srv.status = 403
    r = await run(); expect(r == .failed && fm.fileExists(atPath: dir), "PB-133: a 403 keeps the copy")
    srv.status = 200
    // offline: the copy stays
    srv.down = true
    let before = files()
    r = await run(); expect(r == .failed && files() == before, "PB-133: offline, the copy stays as it is")
    srv.down = false
    // no access (left the organization, or a personal one): the copy goes
    srv.status = 404
    r = await run(); expect(r == .removed && !fm.fileExists(atPath: dir) && P.manifest(support: support, org: org) == nil, "PB-133: no access, no copy")
    srv.status = 200
    // prune: copies of organizations the person is no longer in go; sign-out removes all
    _ = await run()
    let other = P.dir(support: support, org: "o2")
    try? fm.createDirectory(atPath: other, withIntermediateDirectories: true)
    P.prune(support: support, keep: [org])
    expect(fm.fileExists(atPath: dir) && !fm.fileExists(atPath: other) && P.manifest(support: support, org: org) != nil, "PB-118: another organization's copy is removed")
    P.prune(support: support, keep: [])
    expect(!fm.fileExists(atPath: dir) && P.manifest(support: support, org: org) == nil, "PB-118: signed out, no copy stays")
    // review round 2: an empty playbook is no playbook (no block, so the call has no no-evidence rule or card)
    func block() -> [String: Any]? { P.sidecarBlock(support: support, org: org, searchable: P.hasFiles) }
    srv.items = []; srv.deleted = []; srv.files = [:]
    r = await run(); expect(r == .updated && fm.fileExists(atPath: dir) && files().isEmpty && block() == nil,
                            "PB-118: an empty server playbook gives no block (\(files()))")
    srv.put("abababab-0007", "Scan.pdf", 1, "")
    let noText = await P.sync(org: org, support: support, get: srv.get, toText: { src, out in
        try? fm.removeItem(atPath: src); return fm.createFile(atPath: out, contents: Data("<!-- pacenote-read {\"why\":\"image\"} -->\n".utf8))
    }, inCall: { false })
    expect(noText == .updated && P.manifest(support: support, org: org)?.unreadable == 1 && block() == nil,
           "PB-118: a playbook of files without text gives no block")
    srv.put("cdcdcdcd-0008", "answers.md", 1, "We start within two weeks.")
    r = await run(); expect(r == .updated && (block()?["dir"] as? String) == dir, "PB-118: a readable item gives the block")
    srv.items = []; srv.files = [:]
    r = await run(); expect(r == .updated && files().isEmpty && block() == nil, "PB-118: every item deleted on the server, no block again")
    try? fm.removeItem(atPath: support)
}
