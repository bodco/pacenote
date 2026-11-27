import Foundation
import LiveTipsCore

/// PB-53 G3 S3: related evidence in the app, one check group per acceptance line of spec section 16 S3.
func evidencePrepS3PB53() {
    let parentJSON = #"{"id":"s-evidence","n":9,"type":"evidence","title":"Related evidence (project memory)","access":"ok","used":"full","auto":true,"readiness":"partial","reason":"Project memory covers 412 of 678 parts."}"#
    func src(_ j: String) -> SheetSource? { try? JSONDecoder().decode(SheetSource.self, from: Data(j.utf8)) }
    let kidA = src(#"{"id":"s-ev-5f0c2a91d3e84b07","n":7,"type":"evidence_item","title":"Project memory: Acme technical sync, Nov 12","access":"ok","used":"full","auto":true,"parent":"s-evidence","reason":"Linked to item 13 (open on Mike) through: item 13 -> blocks -> SSO integration","item_id":"5f0c2a91d3e84b07","item_kind":"edge","said_at":"2026-11-12T14:00:00Z","size_tokens":1200}"#)
    let kidB = src(#"{"id":"s-ev-9a1e0b2c3d4e5f60","n":8,"type":"evidence_item","title":"Project memory: Globex terms, Nov 1","access":"ok","used":"full","auto":true,"parent":"s-evidence","reason":"Matches the call: net 30","item_id":"9a1e0b2c3d4e5f60","size_tokens":2500}"#)
    let plain = src(#"{"id":"s-1","n":1,"type":"file","title":"agenda.md","access":"ok","used":"full"}"#)
    guard let parent = src(parentJSON), let a = kidA, let b = kidB, let p1 = plain else {
        expect(false, "g3 s3: the fixture rows decode"); return
    }

    // 1. Flag off: no row, no CLI call (the row builder), no request byte; turning the flag off removes snapshots/ only
    let all = [p1, a, b, parent]
    let off = EvidenceSourcesText.rows(all, on: false)
    expect(off.parent == nil && off.children.isEmpty && off.plain.map(\.id) == ["s-1"],
           "g3 s3: flag off: no block row in Sources (so the row never asks the CLI for a snapshot)")
    let on = EvidenceSourcesText.rows(all, on: true)
    expect(on.parent?.id == "s-evidence" && on.children.map(\.id) == [a.id, b.id] && on.plain.map(\.id) == ["s-1"],
           "g3 s3: flag on: one parent row with its items under it, not in the plain list")
    let base: [String: Any] = ["project": ["slug": "acme", "root": "/w/Acme"], "sources": [["path": "/w/Acme/a.md"]]]
    var r0 = base
    EvidencePrep.apply(&r0, on: false, uid: "u1", choices: .init(off: true, unticked: ["5f0c2a91d3e84b07"]))
    let bytes = { (d: [String: Any]) in (try? JSONSerialization.data(withJSONObject: d, options: [.sortedKeys])) ?? Data() }
    expect(bytes(r0) == bytes(base), "g3 s3: flag off: the request is byte-equal (no features, no uid, no evidence field)")
    var stale = base
    stale["features"] = ["evidence_store": true]; stale["evidence"] = ["off": true]
    stale["project"] = ["slug": "acme", "root": "/w/Acme", "evidence_uid": "u1"]
    EvidencePrep.apply(&stale, on: false, uid: nil, choices: nil)
    expect(bytes(stale) == bytes(base), "g3 s3: flag off: a request file written while it was on goes out without the block's fields")
    var r1 = base
    EvidencePrep.apply(&r1, on: true, uid: "u1", choices: .init(unticked: ["5f0c2a91d3e84b07", "bad id"], excludePaths: ["/w/Acme/old.md", " "]))
    let ev1 = r1["evidence"] as? [String: Any]
    expect((r1["features"] as? [String: Bool]) == ["evidence_store": true] && ((r1["project"] as? [String: Any])?["evidence_uid"] as? String) == "u1"
           && (ev1?["exclude_items"] as? [String]) == ["5f0c2a91d3e84b07"] && (ev1?["exclude_paths"] as? [String]) == ["/w/Acme/old.md"]
           && ev1?["off"] == nil,
           "g3 s3: flag on: the flag, the uid and only valid choices (no empty path, no malformed id)")
    var r2 = base
    r2["evidence"] = ["off": true, "exclude_paths": [String](), "exclude_items": [String]()]
    EvidencePrep.apply(&r2, on: true, uid: "u1", choices: .init(unticked: ["5f0c2a91d3e84b07"]))
    expect(((r2["evidence"] as? [String: Any])?["off"] as? Bool) == true && ((r2["evidence"] as? [String: Any])?["exclude_items"] as? [String]) == [],
           "g3 s3: the wizard's own choices in the request win over the series'")
    var envOff: [String: String] = ["PATH": "/bin"]
    EvidencePrep.env(&envOff, on: false, support: "/S")
    var envOn: [String: String] = [:]
    EvidencePrep.env(&envOn, on: true, support: "/S")
    expect(envOff == ["PATH": "/bin"] && envOn["LT_SUPPORT_DIR"] == "/S", "g3 s3: the sheet process gets the store's folder only with the flag on")
    let support = "/Users/you/Library/Application Support/LiveTips"
    let paths = EvidenceSnapshots.removalPaths(support: support, listing: ["u1", "u2", "", ".."])
    let snaps = support + "/evidence/snapshots/"
    expect(paths == [snaps + "u1", snaps + "u2"], "g3 s3: flag off in Settings: each project's snapshots/<uid> folder, from the folder's listing")
    expect(!paths.contains { $0.contains("/ledger") || $0.hasSuffix(".sqlite") || $0.contains("app-requests") || $0.contains("tracker-snapshot") },
           "g3 s3: flag off in Settings: the ledger, the stores, the request lists and the Tracker snapshots stay")
    let tmp = NSTemporaryDirectory() + "pb53s3-" + UUID().uuidString
    let fm = FileManager.default
    for d in ["evidence/snapshots/u1", "evidence/snapshots/u2", "evidence/ledger/u1"] { try? fm.createDirectory(atPath: tmp + "/" + d, withIntermediateDirectories: true) }
    fm.createFile(atPath: tmp + "/evidence/u1.sqlite", contents: Data("x".utf8))
    fm.createFile(atPath: tmp + "/evidence/snapshots/u1/s.evidence.json", contents: Data("{}".utf8))
    let listing = (try? fm.contentsOfDirectory(atPath: EvidenceSnapshots.dir(support: tmp))) ?? []
    for p in EvidenceSnapshots.removalPaths(support: tmp, listing: listing) { try? fm.removeItem(atPath: p) }
    expect(((try? fm.contentsOfDirectory(atPath: tmp + "/evidence/snapshots")) ?? ["?"]).isEmpty && fm.fileExists(atPath: tmp + "/evidence/ledger/u1")
           && fm.fileExists(atPath: tmp + "/evidence/u1.sqlite"), "g3 s3: flag off in Settings: on disk only the snapshot folders go")
    try? fm.removeItem(atPath: tmp)

    // 2. An unticked source reaches exclude_paths, an unticked item exclude_items; both remembered per series
    let refs = [EvidencePrep.DraftRef(path: "/w/Acme/notes.md", uri: nil, checked: false),
                EvidencePrep.DraftRef(path: nil, uri: "https://docs.google.com/document/d/abc/edit", checked: false),
                EvidencePrep.DraftRef(path: "/w/Acme/agenda.md", uri: nil, checked: true)]
    expect(EvidencePrep.excludePaths(sources: refs) == ["/w/Acme/notes.md", "https://docs.google.com/document/d/abc/edit"],
           "g3 s3: an unticked file (by path) and an unticked link (by its link) reach exclude_paths, a ticked one does not")
    expect(EvidencePrep.excludePaths(sources: refs, remembered: ["/w/Acme/agenda.md", "/w/Acme/old.md"]) ==
           ["/w/Acme/notes.md", "/w/Acme/old.md", "https://docs.google.com/document/d/abc/edit"],
           "g3 s3: a file unticked in an earlier sheet of the series stays excluded unless it is ticked now")
    // round 2: a pathless Tracker goes as "tracker", an empty path falls back to the link, LinkedIn never goes
    let tr = [EvidencePrep.DraftRef(type: "tracker", path: nil, uri: nil, checked: false),
              EvidencePrep.DraftRef(type: "web", path: "", uri: "https://acme.example.com/pricing", checked: false),
              EvidencePrep.DraftRef(type: "web", path: "  ", uri: "https://acme.example.com/about", checked: true)]
    expect(EvidencePrep.excludePaths(sources: tr) == ["https://acme.example.com/pricing", "tracker"],
           "g3 s3: an unticked pathless Tracker reaches exclude_paths as \"tracker\", an empty path goes by its link")
    expect(EvidencePrep.excludePaths(sources: [EvidencePrep.DraftRef(type: "tracker", path: nil, uri: nil, checked: true)],
                                     remembered: ["tracker"]).isEmpty,
           "g3 s3: a Tracker ticked again takes the remembered \"tracker\" out")
    expect(EvidencePrep.excludePaths(sources: [EvidencePrep.DraftRef(type: "tracker", path: "/w/Acme/tracker.md", uri: nil, checked: false)])
           == ["/w/Acme/tracker.md"], "g3 s3: a Tracker with a path goes by its path")
    let li = [EvidencePrep.DraftRef(type: "linkedin", path: nil, uri: "https://www.linkedin.com/in/emily-carter", checked: false),
              EvidencePrep.DraftRef(type: "linkedin_manual", path: nil, uri: nil, checked: false),
              EvidencePrep.DraftRef(type: "web", path: nil, uri: "https://linkedin.com/in/david-miller", checked: false)]
    expect(EvidencePrep.excludePaths(sources: li, remembered: ["https://www.linkedin.com/in/sarah-jones"]).isEmpty,
           "g3 s3: a skipped LinkedIn profile never reaches exclude_paths (new or remembered), so stored web pages stay")
    let ukCount = EvidenceSourcesText.count(9, 3700, locale: "uk")
    expect(EvidenceSourcesText.count(9, 3700).vars["t"] == "3,700" && ukCount.vars["t"].map { !$0.contains(",") && $0.hasPrefix("3") && $0.hasSuffix("700") } == true,
           "g3 s3: the token count uses the PM's group separator (3,700 in English, no comma in Ukrainian)")
    var u: [String] = []
    u = EvidencePrep.toggled(u, itemID: "5f0c2a91d3e84b07", ticked: false)
    u = EvidencePrep.toggled(u, itemID: "s-ev-5f0c2a91d3e84b07", ticked: false)
    expect(u == ["5f0c2a91d3e84b07"] && EvidencePrep.excludeItems(unticked: Set(u)) == ["5f0c2a91d3e84b07"],
           "g3 s3: an unticked item reaches exclude_items by item id (never an s-ev row id)")
    expect(EvidencePrep.toggled(u, itemID: "5f0c2a91d3e84b07", ticked: true).isEmpty, "g3 s3: ticking it again takes it out")
    let many = (0..<250).map { String(format: "%016x", $0) }
    expect(many.reduce([String]()) { EvidencePrep.toggled($0, itemID: $1, ticked: false) }.count == EvidencePrep.maxUnticked,
           "g3 s3: the remembered unticks are capped (oldest go first)")
    let mem = EvidencePrep.remembered(on: true, off: true, unticked: u, excludePaths: ["/w/Acme/notes.md"])
    expect(mem == .init(off: true, unticked: u, excludePaths: ["/w/Acme/notes.md"]), "g3 s3: the series remembers the switch, the items and the files")
    expect(EvidencePrep.remembered(on: false, off: true, unticked: u, excludePaths: ["/x"]) == nil
           && EvidencePrep.remembered(on: true, off: false, unticked: [], excludePaths: []) == nil,
           "g3 s3: nothing is remembered with the flag off or when the PM never touched the block")
    if let d = try? JSONEncoder().encode(mem), let back = try? JSONDecoder().decode(EvidencePrep.Choices.self, from: d) {
        expect(back == mem, "g3 s3: the remembered choices survive the series memory file")
    } else { expect(false, "g3 s3: the remembered choices encode") }
    let kept = EvidencePrep.memorySources([["type": "file", "path": "/w/Acme/a.md"], ["type": "evidence_item", "title": "x"],
                                           ["id": "s-evidence", "type": "evidence"], ["id": "s-ev-5f0c2a91d3e84b07", "type": "text"]])
    expect(kept == [["type": "file", "path": "/w/Acme/a.md"]], "g3 s3: the series never remembers a block row as a source")

    // 3. The parent row shows each readiness line of section 8 and the changed and removed lines from the snapshot
    func snap(readiness: [String: Any], items: [[String: Any]] = [], removed: [[String: Any]] = [], changed: Int? = nil,
              truncated: Bool = false, client: String? = nil) -> EvidenceSnapshot? {
        var s: [String: Any] = ["schema": "pacenote.evidence.snapshot/1", "stem": "2026-11-17-1000-acme-weekly-status",
                                "readiness": readiness, "items": items, "removed": removed, "budget": ["truncated": truncated]]
        if let c = client { s["scope"] = ["client": c] }
        var o: [String: Any] = ["ok": true, "snapshot": s]
        if let c = changed { o["changed"] = c }
        return EvidenceSnapshot.parse(o)
    }
    let itemsAB: [[String: Any]] = [["item_id": "5f0c2a91d3e84b07", "quotes": [["quote": "item 13 is blocking the SSO integration",
                                     "uri": "live/2026-11-12-acme-technical-sync/notes.md", "locator": ["lines": [12, 12]]]]],
                                    ["item_id": "9a1e0b2c3d4e5f60", "quotes": [["quote": "payment terms are net 30", "uri": "docs/terms.md"]]]]
    let utc = TimeZone(identifier: "UTC")!
    func keys(_ s: EvidenceSnapshot?, _ p: SheetSource = parent) -> [String] {
        EvidenceSourcesText.parent(snap: s, parent: p, children: [a, b], tz: utc).map(\.key)
    }
    expect(keys(snap(readiness: ["class": "unavailable", "reason": "the store failed its check"])) == ["ev.src.unavailable"],
           "g3 s3: unavailable")
    expect(EvidenceSourcesText.parent(snap: snap(readiness: ["class": "unavailable", "reason": "the store failed its check"]), parent: parent, children: [])
            .first?.vars["reason"] == "the store failed its check", "g3 s3: unavailable names the reason")
    expect(keys(snap(readiness: ["class": "empty"])) == ["ev.src.empty"], "g3 s3: empty")
    expect(keys(snap(readiness: ["class": "off"])) == ["ev.src.off"], "g3 s3: switched off for this sheet")
    expect(keys(snap(readiness: ["class": "links_only", "classes": ["links_only"]], items: itemsAB)) == ["ev.src.linksOnly", "ev.src.count"],
           "g3 s3: links only, then the count")
    let partial = EvidenceSourcesText.parent(snap: snap(readiness: ["class": "partial", "classes": ["partial"], "done": 412, "total": 678], items: itemsAB),
                                             parent: parent, children: [a, b], tz: utc)
    expect(partial.map(\.key) == ["ev.src.partial", "ev.src.count"] && partial[0].vars == ["done": "412", "total": "678"]
           && partial[1].vars == ["n": "2", "t": "3,700"], "g3 s3: partial with its numbers, then 2 items, about 3,700 tokens")
    let both = EvidenceSourcesText.parent(snap: snap(readiness: ["class": "partial", "classes": ["partial", "stale"], "done": 1, "total": 2,
                                                                  "last_pass": "2026-11-20T14:10:00Z"], items: itemsAB),
                                          parent: parent, children: [a, b], tz: utc)
    expect(both.map(\.key) == ["ev.src.partial", "ev.src.stale", "ev.src.count"] && both[1].vars["when"] == "Nov 20, 14:10",
           "g3 s3: partial and stale both show; stale says when")
    expect(keys(snap(readiness: ["class": "links_only", "classes": ["links_only", "partial"], "done": 1, "total": 2], items: itemsAB)) ==
           ["ev.src.linksOnly", "ev.src.count"], "g3 s3: links only wins over partial (one line)")
    expect(keys(snap(readiness: ["class": "ready", "classes": ["ready"], "scope_stale": true], items: itemsAB, client: "acme")) ==
           ["ev.src.scope", "ev.src.count"], "g3 s3: a stale scope says the client's own folders")
    expect(keys(snap(readiness: ["class": "ready"], items: itemsAB, changed: 2, truncated: true)) ==
           ["ev.src.count", "ev.src.truncated", "ev.src.changed"], "g3 s3: the time stop and the changed line from the snapshot")
    expect(keys(snap(readiness: ["class": "ready"], items: itemsAB, changed: 1)).last == "ev.src.changed.one", "g3 s3: 1 item changed")
    let removed = EvidenceSourcesText.parent(snap: snap(readiness: ["class": "ready"], items: [itemsAB[1]],
                                                        removed: [["item_id": "5f0c2a91d3e84b07", "why": "hidden call"],
                                                                  ["item_id": "1111111111111111", "why": "you rejected it"],
                                                                  ["item_id": "2222222222222222", "why": "you rejected it"]]),
                                             parent: parent, children: [a, b], tz: utc)
    expect(removed.map(\.key) == ["ev.src.count.one", "ev.src.removed.one.hidden", "ev.src.removed.rejected", "ev.src.restored"]
           && removed[2].vars["n"] == "2", "g3 s3: removed lines per reason from the snapshot, only items still in it are counted")
    var leftParent = parent
    leftParent.used = .notUsed
    expect(keys(snap(readiness: ["class": "ready"], items: itemsAB), leftParent) == ["ev.src.count", "ev.src.leftOut"],
           "g3 s3: a block left out on this route says so")
    expect(keys(nil) == ["ev.src.count", "ev.src.notSaved"], "g3 s3: no snapshot: the count from the sheet and \"not saved\"")
    let prevOff = EvidencePreview.parse(["ok": true, "readiness": "ready", "items": [["item_id": "5f0c2a91d3e84b07", "reason": "r"]],
                                         "readiness_info": ["class": "partial", "classes": ["partial"], "done": 3, "total": 9]])
    expect(EvidenceSourcesText.wizard(prevOff, off: false).map(\.key) == ["ev.src.partial", "ev.wiz.items.one"]
           && EvidenceSourcesText.wizard(prevOff, off: true).map(\.key) == ["ev.wiz.off"]
           && EvidenceSourcesText.wizard(nil, off: false).map(\.key) == ["ev.wiz.checking"],
           "g3 s3: the wizard row: readiness and the item count, off, and while it checks")

    // 4. The quote is read from the snapshot file, never from the sheet
    var withText = a
    withText.reason = "a sheet row has no quote"
    let s1 = snap(readiness: ["class": "ready"], items: itemsAB)
    let q = EvidenceSnapshot.quotes(for: withText, in: s1)
    expect(q.map(\.quote) == ["item 13 is blocking the SSO integration"] && q.first?.lines == "12"
           && q.first?.uri == "live/2026-11-12-acme-technical-sync/notes.md", "g3 s3: the quote and its locator come from the snapshot")
    expect(EvidenceSnapshot.quotes(for: a, in: nil).isEmpty, "g3 s3: no snapshot, no quote (the sheet is never read for one)")
    expect(EvidenceSnapshot.quotes(for: a, in: snap(readiness: ["class": "ready"], items: [itemsAB[1]])).isEmpty,
           "g3 s3: an item the snapshot no longer holds (removed) shows no quote")
    expect(EvidenceSnapshot.quotes(for: p1, in: s1).isEmpty, "g3 s3: a plain source never gets a snapshot quote")
    expect(EvidenceSnapshot.parse(["ok": true, "snapshot": ["schema": "other"]]) == nil && EvidenceSnapshot.parse(["ok": false]) == nil,
           "g3 s3: only a snapshot the loader returned is read")
    expect(EvidenceSnapshot.stem(base: "/w/Acme/live/2026-11-17-acme-weekly-status/prep-2026-11-17-1000-acme-weekly-status")
           == "2026-11-17-1000-acme-weekly-status", "g3 s3: the snapshot's stem is the sheet base without prep-")

    // 5. An unticked id the build does not select is ignored; an item the preview did not show arrives ticked
    let m = EvidencePrep.match(selected: ["5f0c2a91d3e84b07", "cccccccccccccccc"], unticked: ["5f0c2a91d3e84b07", "dddddddddddddddd"])
    expect(m.ticked == ["cccccccccccccccc"] && m.unticked == ["5f0c2a91d3e84b07"] && m.ignored == ["dddddddddddddddd"],
           "g3 s3: by item id: an unticked id the build does not select is ignored, a new item arrives ticked")
    expect(EvidencePrep.isTicked("cccccccccccccccc", unticked: ["5f0c2a91d3e84b07"]), "g3 s3: an item the preview did not show is ticked")
    let pv = EvidencePrep.Choices(off: true, unticked: ["5f0c2a91d3e84b07"], excludePaths: ["/w/Acme/notes.md", ""]).previewRequest
    expect(Set(pv.keys) == ["exclude_paths"] && (pv["exclude_paths"] as? [String]) == ["/w/Acme/notes.md"],
           "g3 s3: the preview sends the unticked files only: an unticked item stays listed (it can be ticked again), a remembered off still shows the items")

    // The sheet's block rows keep the sidecar's fields through a save (a PM edit does not strip them)
    if let d = try? JSONEncoder().encode(a), let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any] {
        expect(o["item_id"] as? String == "5f0c2a91d3e84b07" && o["item_kind"] as? String == "edge" && o["said_at"] as? String == "2026-11-12T14:00:00Z",
               "g3 s3: an item row keeps item_id, item_kind and said_at through a save")
    } else { expect(false, "g3 s3: an item row encodes") }
    if let d = try? JSONEncoder().encode(parent), let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any] {
        expect(o["readiness"] as? String == "partial", "g3 s3: the parent row keeps its readiness through a save")
    } else { expect(false, "g3 s3: the parent row encodes") }
    if let d = try? JSONEncoder().encode(p1), let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any] {
        expect(o["item_id"] == nil && o["readiness"] == nil, "g3 s3: a plain source gets none of the new keys")
    } else { expect(false, "g3 s3: a plain row encodes") }
}
