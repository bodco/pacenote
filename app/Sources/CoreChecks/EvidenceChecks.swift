import Foundation
import LiveTipsCore

/// PB-88 (PB-52 G2 S5): the app side of project memory, one check group per acceptance line of spec section 17 S5.
func evidenceS5PB88() {
    // 1. Flag off: nothing in config.json or projects.json changes, the setting is hidden, the AI picker keeps three jobs
    var cfg = AppConfig()
    // PB-158 (owner 01.12): on by default; a missing key reads as on and is written once, an explicit false stays off
    expect(EvidenceFlag.on(cfg), "PB-158: the flag is on by default")
    var def = AppConfig()
    expect(EvidenceFlag.applyDefault(&def) && def.features == ["evidence_store": true], "PB-158: the default is written once into config.json")
    expect(!EvidenceFlag.applyDefault(&def), "PB-158: the default is not written twice")
    var offCfg = AppConfig()
    EvidenceFlag.set(&offCfg, on: false)
    expect(!EvidenceFlag.applyDefault(&offCfg) && !EvidenceFlag.on(offCfg), "PB-158: a PM who turned it off stays off")
    if let d = try? JSONEncoder().encode(offCfg), let back = try? JSONDecoder().decode(AppConfig.self, from: d) {
        expect(!EvidenceFlag.on(back), "PB-158: off survives a save and load")
    } else { expect(false, "PB-158: config round trip with the flag off") }
    let cfgJSON = String(data: (try? JSONEncoder().encode(cfg)) ?? Data(), encoding: .utf8) ?? ""
    expect(!cfgJSON.contains("\"features\"") && !cfgJSON.contains("\"evidence\"") && !cfgJSON.contains("evidencePrefs"), "S5: flag off: config.json gets no features key and no evidence route")
    let p0 = Project(name: "Northpoint", slug: "northpoint", root: "/w/Northpoint")
    let pJSON = String(data: (try? JSONEncoder().encode(p0)) ?? Data(), encoding: .utf8) ?? ""
    expect(!pJSON.contains("evidence_uid"), "S5: flag off: projects.json gets no evidence_uid")
    if let d = "{\"name\": \"A\", \"evidence_uid\": \"\"}".data(using: .utf8), let p = try? JSONDecoder().decode(Project.self, from: d) {
        expect(p.evidenceUid == nil, "S5: an empty uid reads as none")
    } else { expect(false, "S5: a project with an empty uid decodes") }
    expect(AIChain.jobs == ["tips", "prep", "after"], "S5: the job list Settings and status iterate stays three jobs")
    EvidenceFlag.set(&cfg, on: true)
    expect(EvidenceFlag.on(cfg) && cfg.features == ["evidence_store": true], "S5: the flag on is features.evidence_store")
    if let d = try? JSONEncoder().encode(cfg), let back = try? JSONDecoder().decode(AppConfig.self, from: d) {
        expect(EvidenceFlag.on(back), "S5: the flag survives a save and load")
    } else { expect(false, "S5: config round trip") }
    EvidenceFlag.set(&cfg, on: false)
    expect(!EvidenceFlag.on(cfg), "S5: the off switch turns the flag off")

    // 2. Project uid: rename and folder change keep it; import by slug keeps it; a changed slug or a re-added folder
    // gets a new one and the old store is listed as orphaned
    var reg = ProjectRegistry()
    reg.projects = [Project(name: "Northpoint", slug: "northpoint", root: "/w/Northpoint"), Project(name: "Globex", slug: "globex", root: "/w/Globex")]
    var n = 0
    let maker = { () -> String in n += 1; return "uid-\(n)" }
    expect(EvidenceUID.mint(&reg, make: maker) && reg.projects.map { $0.evidenceUid } == ["uid-1", "uid-2"], "S5: minted once per project")
    expect(!EvidenceUID.mint(&reg, make: maker), "S5: a second mint changes nothing")
    reg.projects[0].name = "Northpoint Pilot"; reg.projects[0].slug = "northpoint-pilot"; reg.projects[0].root = "/w/Moved/Northpoint"
    expect(reg.projects[0].evidenceUid == "uid-1", "S5: rename and folder change in the app keep the uid")
    var imp = Project(name: "Globex", slug: "globex", root: "/w/Globex"); imp.config = "/ct/globex.md"
    reg.merge(imported: [imp])
    expect(reg.projects.first { $0.slug == "globex" }?.evidenceUid == "uid-2", "S5: merge(imported:) keeps the uid of the project it matches by slug")
    reg.merge(imported: [Project(name: "Globex Inc", slug: "globex-inc", root: "/w/GlobexInc")])
    EvidenceUID.mint(&reg, make: maker)
    let newUid = reg.projects.first { $0.slug == "globex-inc" }?.evidenceUid
    expect(newUid == "uid-3", "S5: an import whose slug changed is a new project with a new uid")
    reg.projects.removeAll { $0.slug == "globex" }
    reg.merge(folders: [Project(name: "Globex", slug: "globex", root: "/w/Globex")])
    EvidenceUID.mint(&reg, make: maker)
    expect(reg.projects.first { $0.slug == "globex" }?.evidenceUid == "uid-4", "S5: a folder removed and added again gets a new uid")
    let files = ["/s/evidence/uid-1.sqlite", "/s/evidence/uid-2.sqlite", "/s/evidence/uid-2.sqlite-wal", "/s/evidence/uid-9.corrupt-20261124.sqlite",
                 "/s/evidence/uid-3.sqlite", "/s/evidence/uid-4.sqlite", "/s/evidence/worker.lock"]
    expect(EvidenceUID.orphans(storeFiles: files, registry: reg) == ["uid-2"], "S5: the old store is listed as orphaned")
    var dup = ProjectRegistry()
    var withUid = Project(name: "Acme", slug: "acme", root: "/w/Acme"); withUid.evidenceUid = "uid-a"
    var withCfg = Project(name: "Acme", slug: "acme-2", root: "/w/Acme/"); withCfg.config = "/ct/acme.md"
    dup.projects = [withUid, withCfg]
    dup.dedupe()
    expect(dup.projects.count == 1 && dup.projects[0].evidenceUid == "uid-a", "S5: one folder twice keeps the uid of either entry")

    // 3. call-active.json for the whole call; a stale one is removed at the next launch
    let state = "/app/state/ai-routes.json"
    expect(CallActive.path(statePath: state) == "/app/state/call-active.json", "S5: call-active.json sits next to ai-routes.json")
    let t0 = Date(timeIntervalSince1970: 1_795_000_000)
    let info = CallActive.Info(startedAt: t0, pid: 4242)
    expect(CallActive.parse(CallActive.payload(info)) == info, "S5: started_at and pid round trip")
    let alive: (Int32) -> Bool = { $0 == 4242 }
    expect(!CallActive.isStale(info, now: t0.addingTimeInterval(3600), pidAlive: alive), "S5: a running call is not stale")
    expect(CallActive.isStale(info, now: t0.addingTimeInterval(6 * 3600 + 1), pidAlive: alive), "S5: older than 6 hours is stale")
    expect(CallActive.isStale(info, now: t0.addingTimeInterval(60), pidAlive: { _ in false }), "S5: a dead pid is stale")
    expect(CallActive.shouldRemoveAtLaunch(CallActive.payload(info), now: t0.addingTimeInterval(60), ownPid: 7, pidAlive: { _ in false }),
           "S5: after a crash the next launch removes the file")
    expect(!CallActive.shouldRemoveAtLaunch(CallActive.payload(info), now: t0.addingTimeInterval(60), ownPid: 7, pidAlive: alive),
           "S5: a file of another live process stays")
    expect(CallActive.shouldRemoveAtLaunch(Data("garbage".utf8), now: t0, ownPid: 7, pidAlive: alive), "S5: an unreadable file is removed")
    expect(!CallActive.shouldRemoveAtLaunch(nil, now: t0, ownPid: 7, pidAlive: alive), "S5: no file, nothing to do")

    // 4. Hide on Home: the state-only pass with a request id, re-sent until listed as applied
    let tg = EvidenceCommand.Target(uid: "uid-1", root: "/w/Northpoint", slug: "northpoint", config: "/s/config.json")
    let recs: [(file: String, project: String, hidden: Bool)] = [
        ("/w/Northpoint/live/2026-11-10-acme-weekly/2026-11-10-1000-acme-weekly.md", "northpoint", true),
        ("/w/Northpoint/live/2026-11-12-1000-sync.md", "", true),
        ("/w/Globex/live/2026-11-12-1100-globex.md", "globex", true),
        ("/w/Northpoint/live/2026-11-13-1000-open.md", "northpoint", false)]
    let hidden = EvidenceLists.hiddenCalls(recs, slug: "northpoint", root: "/w/Northpoint")
    expect(hidden == ["2026-11-10-1000-acme-weekly.md", "2026-11-12-1000-sync.md"], "S5: hidden calls of this project only: \(hidden)")
    let hide = EvidenceCommand.excludeHidden(tg, hidden: hidden, requestID: "r-1")
    expect(Array(hide.prefix(3)) == ["-m", "livetips_m0.evidence", "exclude"] && hide.contains("--request-id") && hide.last == "r-1",
           "S5: hide runs exclude with a request id")
    expect(hide.contains("--config") && hide[hide.firstIndex(of: "--project-uid")! + 1] == "uid-1", "S5: the uid and the config with the flag go along")
    let unhide = EvidenceCommand.excludeHidden(tg, hidden: [], requestID: "r-2")
    expect(unhide[unhide.firstIndex(of: "--hidden-calls")! + 1] == "[]", "S5: unhiding the last call sends the full, empty list")
    var reqs = EvidenceRequests()
    reqs.add(.init(id: "r-1", args: hide, sentAt: t0)); reqs.add(.init(id: "r-1", args: hide, sentAt: t0)); reqs.add(.init(id: "r-2", args: unhide, sentAt: t0))
    expect(reqs.pending.count == 2, "S5: one request per id")
    let applied = EvidenceRequests.appliedIDs(status: ["applied_requests": ["r-2"]])
    expect(reqs.toResend(applied: applied).isEmpty && reqs.staleExcludes(applied: applied),
           "S5 (PB-88 r2): an unapplied hide is not replayed as stored; the current list goes fresh instead")
    reqs.applied(applied)
    expect(reqs.pending.map(\.id) == ["r-1"], "S5: applied ids are dropped")
    expect(EvidenceRequests.appliedIDs(status: ["applied_requests": ["r-3-revoked"]]).contains("r-3"), "S5: a combined request counts by its base id")
    if let d = try? JSONEncoder().encode(reqs), let back = try? JSONDecoder().decode(EvidenceRequests.self, from: d) {
        expect(back == reqs, "S5: the tracker survives a restart")
    } else { expect(false, "S5: request tracker round trip") }

    // PB-88 review round 2. A stale "hide A" (unapplied) must never land after the newer, applied "hide A and B":
    // excludes are dropped and replaced by one fresh request; an unapplied override still replays as it was.
    var mixed = EvidenceRequests()
    let ov = EvidenceCommand.supersede(tg, notionResult: ["ok": true], old: "a", new: "b", requestID: "r-ov", at: t0) ?? []
    mixed.add(.init(id: "r-old", args: EvidenceCommand.excludeHidden(tg, hidden: ["a.md"], requestID: "r-old"), sentAt: t0))
    mixed.add(.init(id: "r-ov", args: ov, sentAt: t0))
    let appliedNew: Set<String> = ["r-new"]
    expect(mixed.toResend(applied: appliedNew).map(\.id) == ["r-ov"], "S5 r2: only the override replays verbatim")
    expect(mixed.staleExcludes(applied: appliedNew), "S5 r2: an unapplied exclude asks for a fresh one")
    mixed.dropExcludes()
    expect(mixed.pending.map(\.id) == ["r-ov"] && !mixed.staleExcludes(applied: []), "S5 r2: the stale exclude is dropped")
    let fresh = EvidenceCommand.exclude(tg, hidden: ["a.md", "b.md"], revoked: ["doc1"], requestID: "r-f") ?? []
    expect(fresh[fresh.firstIndex(of: "--hidden-calls")! + 1] == "[\"a.md\",\"b.md\"]" && fresh[fresh.firstIndex(of: "--revoked")! + 1] == "[\"doc1\"]"
           && fresh.last == "r-f" && EvidenceRequests.isExclude(.init(id: "r-f", args: fresh, sentAt: t0)), "S5 r2: one fresh exclude with both current lists")
    expect(EvidenceCommand.exclude(tg, hidden: nil, revoked: nil, requestID: "r-x") == nil, "S5 r2: nothing changed, nothing sent")
    let onlyRev = EvidenceCommand.exclude(tg, hidden: nil, revoked: [], requestID: "r-y") ?? []
    expect(!onlyRev.contains("--hidden-calls") && onlyRev[onlyRev.firstIndex(of: "--revoked")! + 1] == "[]", "S5 r2: a list left out stays as it is")

    // PB-88 r2/r3: a hide that landed before the pass applied its (older) lists is overwritten by them; the changed
    // list goes again after the pass, an unchanged one does not.
    let rs = EvidenceLists.resync(passedHidden: ["a.md"], passedRevoked: ["doc1"], hidden: ["b.md", "a.md"], revoked: ["doc1"])
    expect(rs.hidden == ["a.md", "b.md"] && rs.revoked == nil, "S5 r2: a hide during the pass is sent again after it: \(rs)")
    let rs2 = EvidenceLists.resync(passedHidden: ["a.md"], passedRevoked: [], hidden: [], revoked: ["doc2"])
    expect(rs2.hidden == [] && rs2.revoked == ["doc2"], "S5 r2: an unhide of the last call and a revoke during the pass go again")
    let rs3 = EvidenceLists.resync(passedHidden: ["b.md", "a.md"], passedRevoked: ["doc1"], hidden: ["a.md", "b.md"], revoked: ["doc1"])
    expect(rs3.hidden == nil && rs3.revoked == nil, "S5 r2: nothing changed during the pass, nothing sent")

    // PB-88 r2: deleting a project's memory keeps its revoked list (else the next index reads the document as active)
    var withRev = EvidenceRequests()
    withRev.revoked = ["doc1"]
    withRev.add(.init(id: "r-9", args: ov, sentAt: t0))
    let afterDel = withRev.afterDelete()
    expect(afterDel.revoked == ["doc1"] && afterDel.pending.isEmpty, "S5 r2: delete keeps the revoked list, drops the sent requests")

    // PB-88 r2: a queued pass never starts during a call; it stays queued and starts after the call
    var q = EvidenceQueue()
    q.add("uid-1", .afterNotes, running: [])
    q.add("uid-1", .indexNow, running: [])
    q.add("uid-2", .indexNow, running: ["uid-2"])
    expect(q.entries.count == 1, "S5 r2: one queued pass per project, none for a project that runs")
    expect(q.next(busy: false, callActive: true) == nil && q.entries.count == 1, "S5 r2: a call started while the pass waited: it stays queued")
    expect(q.next(busy: true, callActive: false) == nil && q.entries.count == 1, "S5 r2: one pass at a time")
    expect(q.next(busy: false, callActive: false)?.uid == "uid-1" && q.entries.isEmpty, "S5 r2: after the call the pass starts")

    // PB-88 r3: state-only requests run one at a time per project, in the order they came; a hide that comes while
    // another hide runs waits, and queued excludes merge into one (its lists are read when it starts, so it carries
    // the newest lists: "hide A" then "hide A and B" can never end as [A]).
    var sq = EvidenceStateQueue()
    sq.add("uid-1", .exclude(hidden: true, revoked: false))                       // hide A
    expect(sq.next("uid-1") == .exclude(hidden: true, revoked: false), "S5 r3: the first hide starts at once")
    sq.add("uid-1", .exclude(hidden: true, revoked: false))                       // hide B while A runs
    expect(sq.next("uid-1") == nil, "S5 r3: a second request of the same project waits for the first to exit")
    sq.add("uid-1", .args(ov))                                                     // a supersede
    sq.add("uid-1", .exclude(hidden: false, revoked: true))                       // a revoke: joins the waiting exclude
    sq.add("uid-1", .args(ov))                                                     // the same override again: one
    expect(sq.waiting["uid-1"] == [.exclude(hidden: true, revoked: true), .args(ov)], "S5 r3: queued excludes merge, in place: \(sq.waiting)")
    sq.add("uid-2", .exclude(hidden: true, revoked: false))
    expect(sq.next("uid-2") == .exclude(hidden: true, revoked: false), "S5 r3: another project does not wait")
    sq.finished("uid-1")
    expect(sq.next("uid-1") == .exclude(hidden: true, revoked: true), "S5 r3: after the first exits, one exclude with both lists")
    expect(sq.next("uid-1") == nil, "S5 r3: still one at a time")
    sq.finished("uid-1")
    expect(sq.next("uid-1") == .args(ov) && sq.waiting["uid-1"] == nil, "S5 r3: then the override, and the queue is empty")
    sq.finished("uid-1")
    expect(sq.next("uid-1") == nil && !sq.running.contains("uid-1"), "S5 r3: nothing left to start")

    // PB-88 r2: a pid reused after a reboot (its process started after the file) does not keep call-active.json
    expect(CallActive.writtenBy(info, processStart: t0.addingTimeInterval(-120)), "S5 r2: the app that wrote the file started before it")
    expect(!CallActive.writtenBy(info, processStart: t0.addingTimeInterval(3600)), "S5 r2: a later process with the same pid did not write it")
    expect(CallActive.writtenBy(info, processStart: nil), "S5 r2: an unknown start time trusts the pid")
    // the real start time of this process: known, in the past, and a file it writes now counts as its own
    let ownStart = CallActive.processStart(getpid())
    expect(ownStart != nil && ownStart! <= Date() && ownStart! > Date().addingTimeInterval(-86400),
           "S5 r2: the start time of this process reads: \(String(describing: ownStart))")
    expect(CallActive.writtenBy(CallActive.Info(startedAt: Date(), pid: getpid()), processStart: CallActive.processStart(getpid())),
           "S5 r2: the running app's own call-active.json is not stale")

    // supersede: the override only after Notion returned ok
    expect(EvidenceCommand.supersede(tg, notionResult: ["ok": false, "error": "403"], old: "a", new: "b", requestID: "r-4", at: t0) == nil,
           "S5: Notion failed: no override")
    expect(EvidenceCommand.supersede(tg, notionResult: [:], old: "a", new: "b", requestID: "r-4", at: t0) == nil, "S5: no answer: no override")
    let old = "01234567-89abcdef-01234567-89abcdef", new = "FFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF"
    if let sup = EvidenceCommand.supersede(tg, notionResult: ["ok": true], old: old, new: new, requestID: "r-4", at: t0) {
        func arg(_ k: String) -> String? { sup.firstIndex(of: k).map { sup[$0 + 1] } }
        expect(sup[2] == "override" && arg("--key") == "notion:0123456789abcdef0123456789abcdef" && arg("--field") == "supersede"
               && arg("--value") == "notion:ffffffffffffffffffffffffffffffff" && arg("--request-id") == "r-4" && arg("--at") != nil,
               "S5: the override names both pages as notion keys: \(sup)")
    } else { expect(false, "S5: Notion ok: the override is built") }

    // a Google document turning denied goes to --revoked; one readable again leaves the list
    let srcs: [[String: Any]] = [["uri": "https://docs.google.com/document/d/1AbCdEfGhIjKlMnOpQrStUv/edit", "access": "denied"],
                                 ["uri": "https://www.notion.so/team/SSO-plan-0123456789abcdef0123456789abcdef", "access": "not_found"],
                                 ["uri": "https://drive.google.com/open?id=1ZzZz", "access": "ok"],
                                 ["uri": "https://northwindlabs.example/about", "access": "denied"]]
    let rv = EvidenceLists.revoked(current: ["1ZzZz", "keep-me"], sources: srcs)
    expect(rv == ["0123456789abcdef0123456789abcdef", "1AbCdEfGhIjKlMnOpQrStUv", "keep-me"], "S5: revoked list: \(rv)")
    let rvArgs = EvidenceCommand.excludeRevoked(tg, revoked: rv, requestID: "r-5")
    expect(rvArgs.contains("--revoked") && !rvArgs.contains("--hidden-calls"), "S5: a lost document runs exclude --revoked")
    // PB-88 r7 (owner decision 24.11, option a): Notion pages the mirror can no longer read join the revoked list
    let nA = "0123456789abcdef0123456789abcdef", nB = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", nC = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    let gid = "1AbCdEfGhIjKlMnOpQrStUv"
    expect(EvidenceLists.notionRevoked(current: [gid], lost: [], archived: [nA], live: []) == [nA, gid],
           "S5 r7: a page archived by the mirror (deleted or unshared) joins the list")
    expect(EvidenceLists.notionRevoked(current: [], lost: [], archived: [nA], live: [nA]) == [],
           "S5 r7: a renamed page (old file archived, same id live) is not revoked")
    expect(EvidenceLists.notionRevoked(current: [], lost: [nB, nC], archived: [], live: [nB]) == [nB],
           "S5 r7: a page in a database that answers 403 joins although its file stays; another project's lost page does not")
    expect(EvidenceLists.notionRevoked(current: [nA, nB, gid], lost: [], archived: [], live: [nB, gid]) == [nA, gid],
           "S5 r7: a page read again leaves; one whose archived file was swept stays; a Google id is never touched")
    expect(EvidenceLists.mirrorLost(state: Data("{\"lost\":{\"01234567-89ab-cdef-0123-456789abcdef\":{\"why\":\"gone\"}}}".utf8)) == [nA]
           && EvidenceLists.mirrorLost(state: nil).isEmpty, "S5 r7: the mirror's lost map as 32 hex")
    let nd = NSTemporaryDirectory() + "pb88-notion-\(UUID().uuidString)/_notion"
    let fm = FileManager.default
    try? fm.createDirectory(atPath: nd + "/_archived/tasks", withIntermediateDirectories: true)
    try? fm.createDirectory(atPath: nd + "/meetings", withIntermediateDirectories: true)
    fm.createFile(atPath: nd + "/meetings/2026-11-18 Kickoff with Mike [\(nB)].md", contents: Data("# x\n".utf8))
    fm.createFile(atPath: nd + "/project.md", contents: Data("---\nnotion_id: aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa\n---\n".utf8))
    fm.createFile(atPath: nd + "/_archived/tasks/2026-10-05 Ship the export [\(nA)].md", contents: Data("# y\n".utf8))
    let scan = EvidenceLists.mirrorIDs(notionDir: nd)
    expect(scan.archived == [nA] && scan.live == [nB, nC],
           "S5 r7: the mirror folder scan by file name and header: \(scan)")
    try? fm.removeItem(atPath: (nd as NSString).deletingLastPathComponent)
    expect(EvidenceLists.googleID("https://docs.google.com/spreadsheets/d/abc123/edit#gid=0") == "abc123"
           && EvidenceLists.googleID("https://example.com/d/abc") == nil, "S5: Google ids only from Google links")

    // stored pages outside the project folder
    let web = EvidenceLists.webDirs(sources: [["type": "web", "path": "/app/state/sheet/web/northwindlabs.com/index.md"],
                                              ["type": "web_page", "path": "/app/state/sheet/web/northwindlabs.com/about.md"],
                                              ["type": "web", "path": "/w/Northpoint/live/x/.work/web/a.com/i.md"],
                                              ["type": "gdoc", "path": "/app/state/sheet/web/x/y.md"]],
                                    root: "/w/Northpoint", webBase: "/app/state/sheet/web")
    expect(web == ["/app/state/sheet/web/northwindlabs.com"], "S5: web dirs: \(web)")

    // the Tracker snapshot only from items the app holds, stable bytes
    // a HubSpot task is keyed with its portal, as identity.tracker_id keys a register item linked to it
    expect(TrackerSnapshot.crmID(portal: "111", task: "9001") == "crm:111:9001", "S5: a HubSpot task is crm:<portal>:<task>")
    expect(TrackerSnapshot.crmID(portal: "", task: "9001") == nil && TrackerSnapshot.crmID(portal: "111", task: "") == nil,
           "S5: no portal or no task, no snapshot item")
    expect(TrackerSnapshot.belongs("Northpoint", name: "Northpoint", slug: "northpoint", notionValue: "")
           && TrackerSnapshot.belongs("northpoint", name: "Northpoint", slug: "northpoint", notionValue: "")
           && TrackerSnapshot.belongs("Northpoint Labs", name: "Northpoint", slug: "northpoint", notionValue: "Northpoint Labs")
           && !TrackerSnapshot.belongs("Globex", name: "Northpoint", slug: "northpoint", notionValue: "")
           && !TrackerSnapshot.belongs("", name: "Northpoint", slug: "northpoint", notionValue: ""),
           "S5: a Tracker item belongs by the project's name, slug or Notion value")
    expect(TrackerSnapshot.edited("2026-11-20T10:15:00.000Z") == "2026-11-20T10:15:00Z"
           && TrackerSnapshot.edited("\"2026-11-20T12:15:00+02:00\"") == "2026-11-20T10:15:00Z"
           && TrackerSnapshot.edited("yesterday") == "" && TrackerSnapshot.edited("") == "",
           "S5: last_edited only as a UTC time the engine reads")
    let items = [TrackerSnapshot.Item(id: TrackerSnapshot.crmID(portal: "111", task: "9001") ?? "", text: "Send the revised SOW",
                                      status: "NOT_STARTED", owner: "Mike", project: "northpoint"),
                 TrackerSnapshot.Item(id: "1234abcd", text: "Plover checklist", status: "Done", due: "2026-11-30",
                                      lastEdited: "2026-11-20T10:15:00Z", project: "northpoint"),
                 TrackerSnapshot.Item(id: "", text: "no id"), TrackerSnapshot.Item(id: "x", text: "")]
    let snap = TrackerSnapshot.json(items)
    expect(snap == TrackerSnapshot.json(items.reversed()), "S5: the snapshot is the same bytes for the same items")
    if let o = (try? JSONSerialization.jsonObject(with: snap)) as? [String: Any], let rows = o["items"] as? [[String: Any]] {
        expect(rows.map { $0["id"] as? String ?? "" } == ["1234abcd", "crm:111:9001"] && rows[1]["owner"] as? String == "Mike"
               && rows[0]["due"] as? String == "2026-11-30", "S5: items with id and text, in the engine's keys")
        expect(rows[0]["last_edited"] as? String == "2026-11-20T10:15:00Z" && rows[1]["last_edited"] == nil
               && rows.allSatisfy { $0["project"] as? String == "northpoint" }, "S5: items carry last_edited and project (spec 5.2 item 5)")
    } else { expect(false, "S5: the snapshot parses") }
    expect(TrackerSnapshot.path(statePath: state, uid: "uid-1") == "/app/state/tracker-snapshot/uid-1.json", "S5: the snapshot path")
    let env = EvidenceCommand.env(base: ["PATH": "/usr/bin", "LT_EVIDENCE": "1"], support: "/Users/you/Library/Application Support/LiveTips",
                                  statePath: state, uid: "uid-1")
    expect(env["LT_SUPPORT_DIR"] == "/Users/you/Library/Application Support/LiveTips" && env["LT_AI_STATE"] == state
           && env["LT_PROJECT_UID"] == "uid-1" && env["LT_EVIDENCE"] == nil, "S5: the store under Application Support, the flag only from config")
    let pass = EvidenceCommand.pass(tg, hidden: hidden, revoked: rv, webDirs: web, tracker: "/app/state/tracker-snapshot/uid-1.json")
    expect(pass[2] == "pass" && ["--hidden-calls", "--revoked", "--web-dirs", "--tracker", "--slug"].allSatisfy(pass.contains), "S5: a pass gets every list")

    // schedule: never during a call; after notes; folder change debounced 10 minutes; idle hourly on power; Index now
    func run(_ t: EvidenceSchedule.Trigger, last: Date? = nil, change: Date? = nil, call: Bool = false, idle: Bool = true, power: Bool = true,
             paused: Bool = false, now: Date = t0) -> Bool {
        EvidenceSchedule.shouldRun(t, now: now, lastPass: last, lastChange: change, callActive: call, idle: idle, onPower: power, paused: paused)
    }
    expect(!run(.indexNow, call: true) && !run(.afterNotes, call: true), "S5: no pass while a call runs")
    expect(run(.afterNotes) && run(.indexNow, paused: true) && !run(.afterNotes, paused: true), "S5: Pause stops the automatic passes only")
    expect(!run(.folderChange, change: t0.addingTimeInterval(-300)) && run(.folderChange, change: t0.addingTimeInterval(-600)), "S5: folder change after 10 quiet minutes")
    expect(run(.idleHourly, last: t0.addingTimeInterval(-3600)) && !run(.idleHourly, last: t0.addingTimeInterval(-1800))
           && !run(.idleHourly, idle: false) && !run(.idleHourly, power: false), "S5: idle hourly only on power")
    expect(!EvidenceSchedule.countsAsPass(["ok": false, "status": "busy"]) && EvidenceSchedule.countsAsPass(["ok": true, "status": "ok"])
           && EvidenceSchedule.countsAsPass([:]), "S5: a pass the engine skipped as busy does not count for the hourly idle check")

    // 5. AIChain: the evidence job runs on any AI and never steps to another cloud AI
    let conn: Set<String> = ["code", "codex", "api", "openai", "gemini", "local"]
    expect(AIChain.allowed("local", job: "evidence") && AIChain.allowed("codex", job: "evidence"), "S5: evidence may run on any AI")
    for chosen in AIChain.defaultOrder {
        let o = AIChain.order(job: "evidence", chosen: chosen, chain: AIChain.defaults(), connected: conn)
        expect(o.first == chosen && o.dropFirst().allSatisfy { $0 == "local" } && o.count <= 2, "S5: \(chosen) steps only to this Mac: \(o)")
    }
    expect(AIChain.order(job: "evidence", chosen: "api", chain: AIChain.setOn(AIChain.defaults(), route: "local", on: false), connected: conn) == ["api"],
           "S5: the model on this Mac off in the chain: no step")
    expect(AIChain.order(job: "evidence", chosen: "api", chain: AIChain.defaults(), connected: ["api", "codex"]) == ["api"], "S5: the model not installed: no step")
    expect(AIChain.order(job: "after", chosen: "api", chain: AIChain.defaults(), connected: conn).count > 2, "S5: other jobs keep the full chain")
    var routes = AppConfig.AIRoutes()
    routes.after = "openai"
    expect(routes.route("evidence") == "openai", "S5: indexing follows the after-call AI by default")
    routes.evidence = "local"
    expect(routes.route("evidence") == "local", "S5: a chosen indexing AI wins")
    let moved = ComponentCatalog.afterRemovingLocal(prep: "code", tips: "api", after: "code", evidence: "local", chain: AIChain.defaults(), connected: ["codex", "api"])
    expect(moved.evidence == "local", "S5 (spec 8.6): removing the model on this Mac keeps indexing on it, never moves it to a cloud AI: \(String(describing: moved.evidence))")
    // nil follows the after-call AI: when that was the model on this Mac, indexing is pinned to it before after moves
    let followed = ComponentCatalog.afterRemovingLocal(prep: "code", tips: "api", after: "local", evidence: nil, chain: AIChain.defaults(), connected: ["codex", "api"])
    expect(followed.after == "codex" && followed.evidence == "local", "S5 (spec 8.6): indexing that followed a local after-call AI stays local: \(followed.after) \(String(describing: followed.evidence))")
    let cloud = ComponentCatalog.afterRemovingLocal(prep: "code", tips: "api", after: "local", evidence: "openai", chain: AIChain.defaults(), connected: ["codex", "api"])
    expect(cloud.evidence == "openai", "S5: an indexing AI the PM chose in the cloud is kept")
    let same = ComponentCatalog.afterRemovingLocal(prep: "code", tips: "api", after: "code", evidence: nil, chain: AIChain.defaults(), connected: ["codex", "api"])
    expect(same.evidence == nil, "S5: indexing that follows a cloud after-call AI keeps following it")
    // the run-time settings (AIRoute.effective) pin it the same way before the after-call AI is replaced
    var pinned = AppConfig.AIRoutes(); pinned.after = "local"; pinned.evidence = nil
    expect(AppConfig.AIRoutes.pinnedEvidence(pinned.evidence, after: pinned.after) == "local", "S5 (spec 8.6): run-time pin keeps local indexing local")
    expect(AppConfig.AIRoutes.pinnedEvidence(nil, after: "code") == nil && AppConfig.AIRoutes.pinnedEvidence("api", after: "local") == "api",
           "S5: run-time pin changes only indexing that follows a local after-call AI")
    // the saved follow-what-is-connected rule (AIDefaults.apply at launch or a sign-in change) keeps local indexing local
    var onLocal = AppConfig.AIRoutes(); onLocal.after = "local"; onLocal.evidence = nil; onLocal.seen = ["codex"]
    let followed2 = AIDefaults.apply(onLocal, connected: ["codex"]).keepingIndexing(from: onLocal)
    expect(followed2.after != "local" && followed2.evidence == "local",
           "S5 (spec 8.6): after moves off a missing local model, indexing stays local: \(followed2.after) \(String(describing: followed2.evidence))")
    var onCloud = AppConfig.AIRoutes(); onCloud.after = "code"; onCloud.evidence = nil
    expect(onCloud.keepingIndexing(from: onCloud).evidence == nil, "S5: unchanged after-call AI leaves indexing as it is")
    // review round 4: indexing that follows a cloud after-call AI never moves to another cloud AI with it
    var onApi = AppConfig.AIRoutes(); onApi.after = "api"; onApi.evidence = nil; onApi.seen = ["api"]
    let run = AIDefaults.runtime(onApi, connected: ["codex"], holdIndexing: true)
    expect(run.after == "codex" && run.route("evidence") == "api",
           "S5 (spec 8.6): run-time after-call AI replaced, indexing stays on the AI it followed: \(run.after) \(run.route("evidence"))")
    let runOff = AIDefaults.runtime(onApi, connected: ["codex"], holdIndexing: false)
    expect(runOff.after == "codex" && runOff.evidence == nil, "S5: flag off, indexing is not touched at run time")
    let runSame = AIDefaults.runtime(onApi, connected: ["api", "codex"], holdIndexing: true)
    expect(runSame.after == "api" && runSame.route("evidence") == "api", "S5: a connected after-call AI keeps indexing on it")
    var chosen = onApi; chosen.evidence = "openai"
    expect(AIDefaults.runtime(chosen, connected: ["codex"], holdIndexing: true).evidence == "openai", "S5: a chosen indexing AI is kept as is")
    let saved = AIDefaults.apply(onApi, connected: ["codex"]).keepingIndexing(from: onApi)
    expect(saved.after == "codex" && saved.evidence == "api",
           "S5 (spec 8.6): saved switch of the after-call AI (a newly connected account) keeps indexing on the old AI: \(saved.after) \(String(describing: saved.evidence))")

    // 6. PB-158 (owner 30.11): one simple line, no ceilings for the PM, words without "index"
    typealias T = EvidenceText
    expect(T.provider(route: "code") == "Anthropic" && T.provider(route: "codex") == "OpenAI" && T.provider(route: "gemini") == "Google"
           && T.provider(route: "local").isEmpty, "PB-158: the provider the privacy line names")
    expect(T.unit(route: "codex") == .pct && T.unit(route: "local") == .min && T.unit(route: "gemini") == .usd, "PB-158: the unit of each route")
    expect(T.percent(1.2) == "1%" && T.percent(0.4) == "0.4%" && T.percent(0) == "0%" && T.percent(40) == "40%", "PB-158: percent words")
    let today = T.Today.parse(["usd": 0.0, "pct": 1.2, "minutes": 0.0, "share": 0.4])
    expect(today == T.Today(pct: 1.2, share: 0.4), "PB-158: today's use from evidence status")
    expect(T.today(today, unit: .pct) == T.Line("mem.today.pct", ["v": "1%"]), "PB-158: \"today 1% of your limit\" on a plan")
    expect(T.today(T.Today(usd: 0.02, share: 0.08), unit: .usd) == T.Line("mem.today.usd", ["v": "$0.02"]), "PB-158: a key shows USD")
    expect(T.today(T.Today(minutes: 3, share: 0.1), unit: .min) == T.Line("mem.today.local"), "PB-158: the model on this Mac")
    expect(T.today(nil, unit: .pct) == T.Line("mem.today.none") && T.today(T.Today(), unit: .usd) == T.Line("mem.today.none"),
           "PB-158: nothing spent today")
    expect(T.today(T.Today(usd: 0.25, share: 1.0), unit: .usd) == T.Line("mem.today.full"), "PB-158: the allowance is used")
    expect(T.today(T.Today(usd: 0.05, share: 0.2), unit: .pct) == T.Line("mem.today.usd", ["v": "$0.05"])
           && T.today(T.Today(pct: 2, share: 0.66), unit: .usd) == T.Line("mem.today.pct", ["v": "2%"])
           && T.today(T.Today(minutes: 4, share: 0.1), unit: .pct) == T.Line("mem.today.local"),
           "PB-158: spent on another AI than the one chosen now: said in the unit actually spent")
    let on = T.summary(on: true, upToDate: 3, total: 4, today: T.Line("mem.today.none"))
    expect(on.line == T.Line("mem.line.on", ["done": "3", "total": "4"]) && on.today == T.Line("mem.today.none"), "PB-158: the one line, on")
    expect(T.summary(on: false, upToDate: 0, total: 4, today: T.Line("mem.today.none")) == (T.Line("mem.line.off"), nil), "PB-158: the one line, off")
    let t1 = Date(timeIntervalSince1970: 1_800_000_000)
    expect(T.upToDate(lastPass: t1, lastChange: nil, running: false) && T.upToDate(lastPass: t1, lastChange: t1.addingTimeInterval(-60), running: false),
           "PB-158: updated after the last change: up to date")
    expect(!T.upToDate(lastPass: nil, lastChange: nil, running: false) && !T.upToDate(lastPass: t1, lastChange: t1.addingTimeInterval(60), running: false)
           && !T.upToDate(lastPass: t1, lastChange: nil, running: true), "PB-158: never updated, a change waits, or updating: not up to date")
    expect(!T.upToDate(lastPass: t1, lastChange: nil, running: false, failed: true),
           "PB-158: the last update failed: not counted as up to date (its row says it could not update)")
    let busy: [String: Any] = ["ok": false, "status": "busy"]
    expect(!EvidenceSchedule.failedAfter(["ok": true], was: true) && EvidenceSchedule.failedAfter(["ok": false, "error": "x"], was: false)
           && EvidenceSchedule.failedAfter(busy, was: true) && !EvidenceSchedule.failedAfter(busy, was: false),
           "PB-158: ok clears a failed update, a failed one sets it, a busy engine keeps the earlier state")
    expect(T.project(running: true, progress: 0.4, lastPass: "Nov 30", waiting: false) == T.Line("mem.p.updating", ["pct": "40%"])
           && T.project(running: false, progress: nil, lastPass: nil, waiting: false) == T.Line("mem.p.none")
           && T.project(running: false, progress: nil, lastPass: "Nov 30", waiting: true) == T.Line("mem.p.waiting")
           && T.project(running: false, progress: nil, lastPass: "Nov 30", waiting: false) == T.Line("mem.p.ready", ["when": "Nov 30"]),
           "PB-158: a project's line")
    let noon = ISO8601DateFormatter().date(from: "2026-11-30T12:00:00Z")!
    var utc = Calendar(identifier: .gregorian); utc.timeZone = TimeZone(identifier: "UTC")!
    func prob(_ st: String, _ err: String = "", ended: String? = "2026-11-30T11:00:00Z", at: Date = noon) -> T.Line? {
        var r: [String: Any] = ["status": st, "error": err]
        if let e = ended { r["ended_at"] = e }
        return T.problem(lastExtract: r, updateFailed: false, now: at, calendar: utc)
    }
    expect(T.problem(lastExtract: nil, updateFailed: true) == T.Line("mem.err.update")
           && prob("failed", "3 errors in a row: HTTP 500") == T.Line("mem.err.read")
           && prob("ceiling", "daily_allowance") == T.Line("mem.err.allowance")
           && prob("ceiling", "plan window above 80%") == T.Line("mem.err.limit")
           && prob("ceiling", "monthly limit of the provider") == T.Line("mem.err.limit")
           && prob("paused_call") == T.Line("mem.err.call")
           && prob("off", "no route chosen for the evidence job") == T.Line("mem.err.noAI")
           && prob("off", "the model on this Mac is not installed or not running") == T.Line("mem.err.local")
           && prob("off", "the model gpt-x has no price (livetips_m0/cost.py PRICES)") == T.Line("mem.err.read"),
           "PB-158: errors in plain words, never the engine's text")
    expect(prob("off", "AI reading of sources is off in Settings") == nil && prob("done") == nil
           && T.problem(lastExtract: nil, updateFailed: false) == nil,
           "PB-158: no problem line when all is well or AI reading is off by choice")
    let tomorrow = noon.addingTimeInterval(13 * 3600)
    expect(prob("ceiling", "daily_allowance", at: tomorrow) == nil && prob("paused_call", at: noon.addingTimeInterval(3 * 3600)) == nil
           && prob("failed", at: noon.addingTimeInterval(2 * 86400)) == nil && prob("failed", ended: nil) == nil,
           "PB-158: an old stop is not shown: the allowance only on its day, a call for 2 hours, the rest for a day")
    expect(T.who(route: "code") == T.Line("mem.ai.who", ["provider": "Anthropic"]) && T.who(route: "local") == T.Line("mem.ai.local"),
           "PB-158: which AI reads a meeting's documents")
    // the engine gets the mode, never a ceiling the PM saved before
    var pb158Prefs = EvidencePrefs(); pb158Prefs.passPct = 90; pb158Prefs.useAI = false
    let limits = pb158Prefs.limits
    expect(limits["mode"] as? String == "on_demand" && limits["extract"] as? Bool == false && limits["topics"] as? String == "lazy"
           && limits["pass"] == nil && limits["day"] == nil && limits["all_day"] == nil, "PB-158: no PM ceilings go to the engine")
    expect((try? JSONDecoder().decode(EvidencePrefs.self, from: Data(#"{"passPct": 10, "topicsEager": true, "paused": true}"#.utf8)))?.paused == true,
           "PB-158: a saved config with the old keys still decodes")
    let tg2 = EvidenceCommand.Target(uid: "uid-1", root: "/w/Northpoint", slug: "northpoint", config: "/c.json")
    let meet = EvidenceCommand.meeting(tg2, requestPath: "/s/r.json")
    expect(meet[2] == "meeting" && Array(meet.suffix(2)) == ["--request-json", "@/s/r.json"]
           && EvidenceCommand.pass(tg2, hidden: [], revoked: [], webDirs: [], tracker: nil).contains("--progress"),
           "PB-158: a pass streams its progress")

    // every key the texts use is in both catalogs, with no long dash and no "index"
    let base = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    func load(_ l: String) -> [String: String] {
        guard let d = try? Data(contentsOf: base.appendingPathComponent("Resources/i18n/\(l).json")),
              let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any] else { return [:] }
        return o.compactMapValues { $0 as? String }
    }
    let en = load("en"), uk = load("uk")
    let keys = en.keys.filter { $0.hasPrefix("mem.") }
    expect(keys.count >= 20, "S5: the project memory texts are in en.json (\(keys.count))")
    expect(Set(keys) == Set(uk.keys.filter { $0.hasPrefix("mem.") }), "S5: en and uk carry the same project memory keys")
    expect(keys.allSatisfy { !(en[$0] ?? "").contains("\u{2014}") && !(uk[$0] ?? "").contains("\u{2014}") }, "S5: no long dash")
    let memoryKeys = keys + en.keys.filter { $0.hasPrefix("ev.src.") } + ["sheet.st.memory"]
    let indexWord = memoryKeys.filter { k in (en[k] ?? "").lowercased().contains("index") || (uk[k] ?? "").lowercased().contains("індекс") }
    expect(indexWord.isEmpty && !(en["sheet.st.memory"] ?? "index").lowercased().contains("index"),
           "PB-158: no \"index\" or \"indexing\" in the project memory texts: \(indexWord)")
    for k in ["mem.line.on", "mem.line.off", "mem.today.none", "mem.today.pct", "mem.today.usd", "mem.today.local", "mem.today.full",
              "mem.updating", "mem.projects", "mem.p.ready", "mem.p.waiting", "mem.p.none", "mem.p.updating", "mem.more", "mem.updateNow",
              "mem.delete", "mem.err.update", "mem.err.read", "mem.err.noAI", "mem.err.allowance", "mem.err.call", "mem.err.local",
              "mem.advanced", "mem.ai.who", "mem.ai.local", "sheet.st.memory"] {
        expect(en[k] != nil && uk[k] != nil, "PB-158: \(k) in both catalogs")
    }
    expect((en["mem.line.on"] ?? "").contains("{today}") && (uk["mem.line.on"] ?? "").contains("{today}")
           && (en["mem.today.pct"] ?? "").contains("of your limit"), "PB-158: the one line carries today's use")
    expect(!keys.contains { (en[$0] ?? "").contains("5-hour") }, "PB-158: no 5-hour limit words")
    // PB-289: the build's stage "memory" has its own text; sheet.st.memory stays the on-demand read before a build
    expect(en["sheet.st.project_memory"] == "Reading project memory" && uk["sheet.st.project_memory"] == "Читаю пам'ять проєкту"
           && en["sheet.st.memory"] != en["sheet.st.project_memory"], "PB-289: the project memory stage text in both catalogs")
    // PB-122 legal-T3: mem.consent.local (named by the SX3 spec, section 10) went with PB-158; its successor is mem.ai.local
    expect(en["mem.consent.local"] == nil && !(en["mem.ai.local"] ?? "").lowercased().contains("stay"),
           "PB-122 legal-T3: the local reading line no longer promises that documents stay on this Mac")
    promiseGrepTriage(app: base)
}

/// PB-122 legal-T3 (SX3 spec, section 10, acceptance grep): every app text line the two promise greps find (i18n,
/// tips window, InfoPlist, rules/ except whatsnew.yaml and generated/) is named in docs/specs/PB-122-grep-triage.md
/// with a status. i18n hits are named by key; other files by "path: fragment" (a piece of the line), never by line number.
func promiseGrepTriage(app: URL) {
    let repo = app.deletingLastPathComponent()
    let patterns = [
        #"(stay(s|ed)?|kept|saved|lives?) (on|in) (this|your|the) Mac|stay(s)? in your|never (leave|leaves|go|goes|sent)|(leave|leaves) (this|the) Mac|not sent|not touched|nothing (in it )?(goes|leaves)|only the link|transcripts?.{0,80}server|\*\*never\*\*|offline|sync (is )?o(n|ff)|don.t sync|leave (this|that) call out"#,
        #"лиша(є|ю)ться (на|в|у) (цьому|вашому|ваших|папці|папках|Mac|Мак)|лиша(є|ю)ться\.|лишилось на|залиша(є|ють)|не покида|не надсила|не йде|не виходить|не зачіпа|лише посилання|\*\*ніколи\*\*|офлайн|без мережі|не синхроніз"#,
    ].compactMap { try? NSRegularExpression(pattern: $0, options: [.caseInsensitive]) }
    expect(patterns.count == 2, "PB-122 legal-T3: both acceptance greps compile")
    func hit(_ s: String) -> Bool { patterns.contains { $0.firstMatch(in: s, range: NSRange(s.startIndex..., in: s)) != nil } }

    guard let triage = try? String(contentsOf: repo.appendingPathComponent("docs/specs/PB-122-grep-triage.md"), encoding: .utf8) else {
        expect(false, "PB-122 legal-T3: docs/specs/PB-122-grep-triage.md is missing"); return
    }
    var keys = Set<String>(), fragments: [(path: String, text: String)] = [], badRows: [String] = []
    for row in triage.components(separatedBy: "\n") where row.hasPrefix("| `") {
        let cells = row.split(separator: "|", omittingEmptySubsequences: false).map { $0.trimmingCharacters(in: .whitespaces) }
        guard cells.count >= 4 else { badRows.append(row); continue }
        let id = cells[1].trimmingCharacters(in: CharacterSet(charactersIn: "`")), status = cells[2].lowercased()
        guard ["changed", "stays true", "not user text"].contains(status), !cells[3].isEmpty else { badRows.append(id); continue }
        if let r = id.range(of: ": "), id[..<r.lowerBound].contains("/") {
            fragments.append((String(id[..<r.lowerBound]), String(id[r.upperBound...])))
        } else { keys.insert(id) }
    }
    expect(badRows.isEmpty, "PB-122 legal-T3: every triage row has a status (changed, stays true, not user text) and a reason: \(badRows.prefix(5))")

    var files: [String] = ["app/Resources/i18n/en.json", "app/Resources/i18n/uk.json"]
    for dir in ["app/Resources/tips", "app/Resources/InfoPlist", "rules"] {
        guard let walk = FileManager.default.enumerator(atPath: repo.appendingPathComponent(dir).path) else { continue }
        for case let rel as String in walk {
            let path = dir + "/" + rel
            if path.hasPrefix("rules/generated") || path == "rules/whatsnew.yaml" { continue }
            var isDir: ObjCBool = false
            if FileManager.default.fileExists(atPath: repo.appendingPathComponent(path).path, isDirectory: &isDir), !isDir.boolValue {
                files.append(path)
            }
        }
    }
    var untriaged: [String] = [], scanned = 0
    for path in files {
        guard let text = try? String(contentsOf: repo.appendingPathComponent(path), encoding: .utf8) else { continue }
        scanned += 1
        if path.hasPrefix("app/Resources/i18n/"),
           let o = (try? JSONSerialization.jsonObject(with: Data(text.utf8))) as? [String: Any] {
            for (k, v) in o { if let s = v as? String, hit(s), !keys.contains(k) { untriaged.append(k) } }
            continue
        }
        for line in text.components(separatedBy: "\n") where hit(line) {
            if !fragments.contains(where: { $0.path == path && line.contains($0.text) }) {
                untriaged.append("\(path): \(line.trimmingCharacters(in: .whitespaces).prefix(70))")
            }
        }
    }
    expect(scanned >= 10, "PB-122 legal-T3: the promise grep reads the app texts and rules (\(scanned) files)")
    expect(untriaged.isEmpty, "PB-122 legal-T3: \(untriaged.count) promise grep hits are not in docs/specs/PB-122-grep-triage.md: \(Array(Set(untriaged)).sorted().prefix(8))")
}

/// PB-54 G4: the live tips engine gets the flag and the project's uid only with the flag on (spec section 2).
func evidenceLivePB54() {
    var reg = ProjectRegistry()
    var p = Project(name: "Northpoint", slug: "northpoint", root: "/w/Northpoint"); p.evidenceUid = "uid-n"
    reg.projects = [p, Project(name: "Globex", slug: "globex", root: "/w/Globex")]
    expect(EvidenceLive.sidecarBlock(flagOn: false, registry: reg, root: "/w/Northpoint") == nil, "G4: flag off: the engine config is unchanged")
    let on = EvidenceLive.sidecarBlock(flagOn: true, registry: reg, root: "/w/Northpoint/")
    expect((on?["features"] as? [String: Bool]) == ["evidence_store": true] && (on?["evidence"] as? [String: String]) == ["uid": "uid-n"],
           "G4: flag on: the flag and the uid of the call's project")
    expect(EvidenceLive.sidecarBlock(flagOn: true, registry: reg, root: "/w/Globex") == nil, "G4: a project without a uid: unchanged")
    expect(EvidenceLive.sidecarBlock(flagOn: true, registry: reg, root: "") == nil, "G4: no project folder: unchanged")
}

/// PB-55 G5: callnotes gets the project memory block only with the flag on, and the call page reads ### What changed.
func evidenceAfterPB55() {
    var reg = ProjectRegistry()
    var p = Project(name: "Northpoint", slug: "northpoint", root: "/w/Northpoint"); p.evidenceUid = "uid-n"
    reg.projects = [p, Project(name: "Globex", slug: "globex", root: "/w/Globex")]
    expect(EvidenceLive.notesArgs(flagOn: false, registry: reg, root: "/w/Northpoint").isEmpty, "G5: flag off: callnotes runs with the same arguments")
    expect(EvidenceLive.notesArgs(flagOn: true, registry: reg, root: "/w/Globex").isEmpty, "G5: a project without a uid: unchanged")
    let on = EvidenceLive.notesArgs(flagOn: true, registry: reg, root: "/w/Northpoint")
    expect(on == ["--evidence", "{\"evidence\":{\"uid\":\"uid-n\"},\"features\":{\"evidence_store\":true}}"], "G5: flag on: the block of the call's project (\(on))")
    let notes = """
    ## Meeting notes
    ### TL;DR
    Pilot.
    ### Action items
    - [11:01:12] **David**: send Sarah the updated invoice export mockup
    ### What changed
    - [11:01:12] Updated, not new: «send Sarah the updated invoice export mockup» is the task «send Sarah the invoice export mockup» of 2026-11-11. Source: commitments register, line 6.
    - May replace the decision «Globex export is CSV only»: «Globex export is CSV only, no PDF.» (from notes). Source: live/x.notes.md, line 9.
    ### Unclear
    - Sarah's last name

    ## Topics
    """
    let m = MeetingNotes.parse(notes)
    expect(m?.changed.count == 2 && m?.changed.first?.t == "11:01:12" && (m?.changed.first?.text ?? "").hasPrefix("Updated, not new: «")
           && m?.changed.last?.t == "" && m?.actions.count == 1 && m?.unclear.count == 1, "G5: ### What changed is read with its times, the rest as before")
    expect(MeetingNotes.parse(notes.replacingOccurrences(of: "### What changed", with: "### Something else"))?.changed.isEmpty == true,
           "G5: notes without the section have no changes (flag off)")
    let base = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    func load(_ l: String) -> [String: String] {
        guard let d = try? Data(contentsOf: base.appendingPathComponent("Resources/i18n/\(l).json")),
              let o = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any] else { return [:] }
        return o.compactMapValues { $0 as? String }
    }
    let en = load("en"), uk = load("uk")
    expect(en["page.mn.changed"] == "What changed" && uk["page.mn.changed"] == "Що змінилося", "G5: the block title in both catalogs")
}

/// PB-382: the launch sweep's command, its app.log line and the held store.
func evidenceOrphansPB382() {
    let cfg = "/Users/example/Library/Application Support/Pacenote Dev/config.json"
    expect(EvidenceCommand.reap(config: cfg) == ["-m", "livetips_m0.evidence", "reap", "--config", cfg],
           "PB-382: the sweep names this data folder's config.json, so another app's passes are never touched")
    expect(EvidenceOrphans.logLine(["ok": true, "ended": 0]) == nil, "PB-382: nothing ended, no app.log line")
    expect(EvidenceOrphans.logLine(["ok": true, "ended": 1, "killed": 0])
           == "project memory: ended 1 memory update left running by an earlier run of the app", "PB-382: one line at launch")
    expect(EvidenceOrphans.logLine(["status": "done", "reaped": 2])?.hasPrefix("project memory: ended 2 memory updates") == true,
           "PB-382: a pass that ended leftovers before it ran says so once")
    let line = EvidenceOrphans.logLine(["ended": 3, "pids": [501, 502, 503]]) ?? ""
    expect(!line.contains("501") && !line.contains("/"), "PB-382: the line has counts only, no pid or path")
    expect(EvidenceOrphans.held(["ok": false, "status": "busy", "why": "another pass is running"]),
           "PB-382: a busy answer means the store is held by another update")
    expect(!EvidenceOrphans.held(["ok": true, "status": "done"]) && !EvidenceOrphans.held(EvidenceEngine.missingOutput),
           "PB-382: a pass that ran, or a missing engine, is not a held store")
    expect(EvidenceSchedule.countsAsPass(["status": "orphan", "ok": true]), "PB-382: a pass ended by its app's quit still ran")
}
