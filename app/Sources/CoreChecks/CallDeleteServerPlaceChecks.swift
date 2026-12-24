import Foundation
import LiveTipsCore

/// PB-6 T7c: the server place of "Delete call…" (spec docs/specs/PB-6-delete-call-everywhere.md, 4.4 Server; test 5 and
/// the server account lines of test 8). One operation for the sheet and for "Delete from server…": the ids come from the
/// journal (never from the state file), the account and organization are checked before any DELETE, 204 is deleted and
/// 404 or 410 already gone only after that check, a running sync is `busy` (a failed row, never a quiet success), and
/// the `removed` state is written only while the state file is still there. Fake server, real state files in a temp dir.
func callDeleteServerPlacePB6() async {
    let fm = FileManager.default
    let dir = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("pb6-t7c-\(UUID().uuidString)")
    defer { try? fm.removeItem(at: dir) }
    let calls = dir.appendingPathComponent("calls"), trash = dir.appendingPathComponent("trash"), support = dir.appendingPathComponent("support")
    for d in [calls, trash, support] { try? fm.createDirectory(at: d, withIntermediateDirectories: true) }

    let team = "11111111-1111-1111-1111-111111111111", personal = "22222222-2222-2222-2222-222222222222"
    let callID = "33333333-3333-3333-3333-333333333333"
    func me(_ user: String = "u-mike", orgs: [PacenoteServer.Org]? = nil) -> PacenoteServer.Me {
        PacenoteServer.Me(email: "mike@example.com", name: "Mike",
                          orgs: orgs ?? [PacenoteServer.Org(id: personal, name: "Mike", kind: "personal", role: "owner", plan: "solo"),
                                         PacenoteServer.Org(id: team, name: "Acme", kind: "team", role: "member", plan: "team")],
                          userID: user)
    }

    /// The fake server: one answer per DELETE, every path sent is logged.
    final class Server: @unchecked Sendable {
        let lock = NSLock()
        var status = 204
        var problem = ""
        var sent: [String] = []
        var claimed = 0, released = 0
        var busy = false
        var me: PacenoteServer.Me?
        func io(abandoned: @escaping () -> Bool = { false }) -> CallDeleteServer.IO {
            CallDeleteServer.IO(
                claimCall: { self.lock.withLock { () -> Bool in if self.busy { return false }; self.claimed += 1; return true } },
                release: { self.lock.withLock { self.released += 1 } },
                me: { self.lock.withLock { self.me } },
                send: { path in self.lock.withLock { () -> (Int, String) in self.sent.append("DELETE " + path); return (self.status, self.problem) } },
                abandoned: abandoned)
        }
    }
    func statePath(_ name: String) -> String { calls.appendingPathComponent(name + ".sync.json").path }
    func putState(_ path: String, callID id: String? = nil, orgID: String? = nil) {
        var st = CallSync.State(); st.callID = id ?? callID; st.orgID = orgID ?? team; st.hashes = ["call": "abc"]; st.skip = true
        _ = st.save(path)
    }
    func ids(callID id: String? = nil, orgID: String? = nil, user: String = "u-mike", path: String) -> DeleteIDs {
        var i = DeleteIDs(); i.serverCallID = id ?? callID; i.serverOrgID = orgID ?? team; i.serverUserID = user; i.serverStatePath = path
        return i
    }
    func run(_ s: Server, _ i: DeleteIDs, trustSignedIn: Bool = false) async -> ServerDeleteOutcome {
        await CallDeleteServer.run(callID: i.serverCallID, orgID: i.serverOrgID, userID: trustSignedIn ? nil : i.serverUserID,
                                   statePath: i.serverStatePath, io: s.io())
    }

    // a team call: the DELETE carries the org query; 204 is deleted; the state is written `removed`, the PM's choices kept
    var s = Server(); s.me = me()
    var p = statePath("a"); putState(p)
    var o = await run(s, ids(path: p))
    var st = CallSync.State.load(p)
    expect(o.result == .deleted && s.sent == ["DELETE /v1/calls/\(callID)?org_id=\(team)"],
           "PB-6 T7c: a team call is deleted with its org query: \(o.result) \(s.sent)")
    expect(st?.removed == true && st?.callID == "" && st?.skip == true, "PB-6 T7c: the state is written removed, Don't sync kept")
    if case .written = o.state {} else { expect(false, "PB-6 T7c: the state write is reported: \(String(describing: o.state))") }
    expect(s.claimed == 1 && s.released == 1, "PB-6 T7c: the call is claimed for the delete and released after")
    expect(o.result.step == .deleted, "PB-6 T7c: deleted is a deleted step")

    // 410 and 404 are already gone, trusted because the account and org check passed
    for code in [410, 404] {
        s = Server(); s.me = me(); s.status = code
        p = statePath("gone\(code)"); putState(p)
        o = await run(s, ids(path: p))
        expect(o.result == .alreadyGone && o.result.step == .alreadyGone && CallSync.State.load(p)?.removed == true,
               "PB-6 T7c: \(code) is already gone and the state is removed: \(o.result)")
    }
    // any other answer is failed with the server's text, nothing written
    s = Server(); s.me = me(); s.status = 500; s.problem = "Internal error"
    p = statePath("e500"); putState(p)
    o = await run(s, ids(path: p))
    expect(o.result == .failed("Internal error") && o.state == nil && CallSync.State.load(p)?.callID == callID,
           "PB-6 T7c: a 500 is failed with the server's text and the state stays: \(o.result)")
    s = Server(); s.me = me(); s.status = 403
    o = await run(s, ids(path: p))
    expect(o.result == .failed("HTTP 403"), "PB-6 T7c: an answer with no text names its code: \(o.result)")

    // the personal space: an empty orgID, and the personal org's own id, send no org query (the server's default)
    s = Server(); s.me = me()
    p = statePath("home"); putState(p, orgID: "")
    o = await run(s, ids(orgID: "", path: p))
    expect(o.result == .deleted && s.sent == ["DELETE /v1/calls/\(callID)"], "PB-6 T7c: an empty orgID with the same user sends no org query: \(s.sent)")
    s = Server(); s.me = me()
    o = await run(s, ids(orgID: personal, path: statePath("home2")))
    expect(o.result == .deleted && s.sent == ["DELETE /v1/calls/\(callID)"], "PB-6 T7c: the personal org sends no org query, as the sync does: \(s.sent)")

    // the account check: nothing is sent when `me` cannot be read, for another user, or for an org that is not `me`'s
    s = Server(); s.me = nil
    o = await run(s, ids(path: statePath("x")))
    expect(o.result == .failed(CallDeleteServer.signedOut) && s.sent.isEmpty, "PB-6 T7c: me nil sends no DELETE: \(o.result)")
    s = Server(); s.me = me("u-emily")
    o = await run(s, ids(path: statePath("x")))
    expect(o.result == .failed(CallDeleteServer.otherAccount) && s.sent.isEmpty, "PB-6 T7c: another userID sends no DELETE: \(o.result)")
    s = Server(); s.me = me("u-emily")
    o = await run(s, ids(orgID: "", path: statePath("x")))
    expect(o.result == .failed(CallDeleteServer.otherAccount) && s.sent.isEmpty, "PB-6 T7c: another userID sends nothing for the personal space either")
    s = Server(); s.me = me(orgs: [PacenoteServer.Org(id: personal, name: "Mike", kind: "personal", role: "owner", plan: "solo")])
    o = await run(s, ids(path: statePath("x")))
    expect(o.result == .failed(CallDeleteServer.otherAccount) && s.sent.isEmpty, "PB-6 T7c: an org that is not me's sends no DELETE: \(o.result)")
    // an empty snapshot or an empty me.userID never counts as the same account
    s = Server(); s.me = me()
    o = await run(s, ids(user: "", path: statePath("x")))
    expect(o.result == .failed(CallDeleteServer.otherAccount) && s.sent.isEmpty, "PB-6 T7c: an empty user snapshot never matches")
    s = Server(); s.me = me("")
    o = await run(s, ids(user: "", path: statePath("x")))
    expect(o.result == .failed(CallDeleteServer.otherAccount) && s.sent.isEmpty, "PB-6 T7c: an empty me.userID never matches")
    // "Delete from server…" trusts the signed-in user (the state does not record who sent the call), never a nil me
    s = Server(); s.me = me("u-emily")
    o = await run(s, ids(path: statePath("y")), trustSignedIn: true)
    expect(o.result == .deleted && s.sent.count == 1, "PB-6 T7c: the server-only action trusts the signed-in user")
    s = Server(); s.me = nil
    o = await run(s, ids(path: statePath("y")), trustSignedIn: true)
    expect(o.result == .failed(CallDeleteServer.signedOut) && s.sent.isEmpty, "PB-6 T7c: the server-only action still needs me")
    // ids that cannot go in a path are never sent: a bad call id, an org id the query would drop (the personal space)
    s = Server(); s.me = me()
    o = await run(s, ids(callID: "../orgs", path: statePath("x")))
    expect(o.result == .failed(CallDeleteServer.noCallID) && s.sent.isEmpty, "PB-6 T7c: a call id that is not an id is never sent")
    o = await run(s, ids(callID: "", path: statePath("x")))
    expect(o.result == .failed(CallDeleteServer.noCallID) && s.sent.isEmpty, "PB-6 T7c: no call id, nothing sent")
    let odd = "org-team"
    s = Server(); s.me = me(orgs: [PacenoteServer.Org(id: odd, name: "Acme", kind: "team", role: "member", plan: "team")])
    o = await run(s, ids(orgID: odd, path: statePath("x")))
    expect(o.result == .failed(CallDeleteServer.badOrg) && s.sent.isEmpty, "PB-6 T7c: a team org id the query cannot carry never deletes in the personal space")

    // busy: a running sync of the call is a failed row, never a success, and nothing is sent
    s = Server(); s.me = me(); s.busy = true
    p = statePath("busy"); putState(p)
    o = await run(s, ids(path: p))
    expect(o.result == .busy && o.result.step == .failed(CallDeleteServer.busyText) && s.sent.isEmpty && s.released == 0
           && CallSync.State.load(p)?.callID == callID, "PB-6 T7c: a running sync gives busy, a failed row: \(o.result)")
    // a step that stopped waiting sends nothing
    s = Server(); s.me = me()
    o = await CallDeleteServer.run(callID: callID, orgID: team, userID: "u-mike", statePath: statePath("x"), io: s.io(abandoned: { true }))
    expect(o.result == .failed(CallDeleteServer.timedOut) && s.sent.isEmpty && s.released == 1, "PB-6 T7c: an abandoned step sends nothing")

    // the state file: in the Trash (missing) nothing is written there and none appears; another call id is left alone;
    // a state that cannot be read is a note, and the step is still deleted (the server copy is gone, the ledger holds it)
    s = Server(); s.me = me()
    p = statePath("trashed")
    o = await run(s, ids(path: p))
    expect(o.result == .deleted && o.state == .notThere && !fm.fileExists(atPath: p), "PB-6 T7c: no state file is created after the DELETE")
    s = Server(); s.me = me()
    p = statePath("other"); putState(p, callID: "44444444-4444-4444-4444-444444444444")
    o = await run(s, ids(path: p))
    expect(o.result == .deleted && o.state == .unchanged && CallSync.State.load(p)?.callID == "44444444-4444-4444-4444-444444444444",
           "PB-6 T7c: a state of another server call is not changed")
    s = Server(); s.me = me()
    p = statePath("bad"); try? Data("{not json".utf8).write(to: URL(fileURLWithPath: p))
    o = await run(s, ids(path: p))
    expect(o.result == .deleted && o.state == .failed && ((try? String(contentsOfFile: p, encoding: .utf8)) ?? "") == "{not json",
           "PB-6 T7c: an unreadable state is a note on a deleted step and is not written over")

    // the journal copy at confirm time: the state's ids and the account's user id
    var cur = CallSync.State(); cur.callID = callID; cur.orgID = team
    let j = CallDeleteServer.journalIDs(DeleteIDs(), state: cur, statePath: "/Users/example/a.sync.json", me: me())
    expect(j.serverCallID == callID && j.serverOrgID == team && j.serverUserID == "u-mike" && j.serverStatePath == "/Users/example/a.sync.json",
           "PB-6 T7c: the journal keeps the call id, org, user and state path")

    // test 5: Local succeeds and Server fails (500); the state file goes to the fake Trash; Retry sends the DELETE with
    // the journal's org and ends deleted, with nothing written where the state file was
    final class Exec: DeleteStepExecutor {
        let server: Server, trash: URL
        init(_ s: Server, trash: URL) { server = s; self.trash = trash }
        func run(_ place: DeletePlace, ids: DeleteIDs, callKey: String) -> DeleteStepResult {
            switch place {
            case .server:
                final class Box: @unchecked Sendable { var r: ServerDeleteOutcome? }
                let b = Box(), sem = DispatchSemaphore(value: 0), io = server.io()
                Task.detached {
                    b.r = await CallDeleteServer.run(callID: ids.serverCallID, orgID: ids.serverOrgID, userID: ids.serverUserID,
                                                     statePath: ids.serverStatePath, io: io)
                    sem.signal()
                }
                sem.wait()
                return b.r?.result.step ?? .failed("no result")
            case .local:
                let from = URL(fileURLWithPath: ids.serverStatePath)
                try? FileManager.default.moveItem(at: from, to: trash.appendingPathComponent(from.lastPathComponent))
                return .deleted
            default: return .deleted
            }
        }
    }
    s = Server(); s.me = me(); s.status = 500; s.problem = "Internal error"
    p = statePath("2026-12-04-1000-weekly-sync"); putState(p)
    let key = "2026-12-04-1000-weekly-sync"
    let entry = DeleteJournalEntry(callKey: key, project: "acme", title: "Weekly sync with Emily", plan: [.server, .local],
                                   ids: CallDeleteServer.journalIDs(DeleteIDs(), state: CallSync.State.load(p) ?? CallSync.State(), statePath: p, me: me()))
    let ex = Exec(s, trash: trash)
    func off<T>(_ work: @escaping () -> T) async -> T {
        await withCheckedContinuation { k in DeleteStore.queue.async { k.resume(returning: work()) } }
    }
    var ran: DeleteJournalEntry?
    if case let .ran(x) = await off({ CallDeleteRunner.runNow(entry, dir: support, executor: ex) }) { ran = x }
    expect(ran?.result(.server) == .failed("Internal error") && ran?.result(.local) == .deleted && !fm.fileExists(atPath: p),
           "PB-6 T7c: the server step fails, local trashes the state file")
    s.lock.withLock { s.status = 204; s.sent = [] }
    if case let .ran(x) = await off({ CallDeleteRunner.retryNow(entryID: entry.id, dir: support, executor: ex) }) { ran = x }
    let led = DeleteStore.readLedger(dir: support)
    let retrySent: [String] = s.lock.withLock { s.sent }
    let journalEmpty = DeleteStore.readJournal(dir: support)?.entries.isEmpty == true
    let serverDeleted = led?.isDeleted(key, .server) == true
    expect(ran?.result(.server) == .deleted && retrySent == ["DELETE /v1/calls/\(callID)?org_id=\(team)"]
           && !fm.fileExists(atPath: p) && serverDeleted && journalEmpty,
           "PB-6 T7c: Retry deletes with the journal's ids after the state file went to the Trash: \(String(describing: ran?.result(.server)))")

    callDeleteServerPlaceAppPB6()
}

/// The app side, read as source (CoreChecks does not link the app): one operation for both entry points, the busy
/// claim on the sync's own `running` set with no wait, and the step that refuses on the main thread; the guard indexes it.
func callDeleteServerPlaceAppPB6() {
    let app = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("LiveTips")
    func read(_ name: String) -> String { (try? String(contentsOf: app.appendingPathComponent(name), encoding: .utf8)) ?? "" }
    let svc = read("CallSyncService.swift")
    func body(_ marker: String) -> String {
        guard let r = svc.range(of: marker) else { return "" }
        let rest = svc[r.lowerBound...], after = rest.dropFirst(marker.count)
        // up to the next function of the class, whichever comes first
        let ends = ["\n    func ", "\n    private func "].compactMap { after.range(of: $0)?.lowerBound }
        return String(rest[..<(ends.min() ?? rest.endIndex)])
    }
    let copy = body("func deleteServerCopy(callID: String, orgID: String, statePath: String")
    expect(copy.contains("CallDeleteServer.run(callID: callID, orgID: orgID, userID: userID, statePath: statePath"),
           "PB-6 T7c: deleteServerCopy runs the one server operation")
    expect(copy.contains("claimCall: { await self.claimDelete(t) }") && !copy.contains("return nil"),
           "PB-6 T7c: deleteServerCopy claims the call on the sync's running set and never returns a quiet nil")
    let claim = body("private func claimDelete(_ t: String) -> Bool")
    expect(claim.contains("guard !running.contains(t) else { return false }") && claim.contains("running.insert(t)") && !claim.contains("await"),
           "PB-6 T7c: the busy check and the claim happen with no wait between them")
    let old = body("func deleteFromServer(_ t: String) async -> String?")
    // 0.34.2: the owner kept with the call goes along, so another account's delete is refused before the server is asked
    expect(old.contains("await deleteServerCopy(callID: st.callID, orgID: st.orgID, statePath: path,")
           && old.contains("userID: owner, transcript: t)") && old.contains("await ownerNow(st, orgID: st.orgID)")
           && !old.contains("PacenoteAccount.shared.api(\"DELETE\""),
           "PB-6 T7c: Delete from server… is a thin wrapper over deleteServerCopy")
    // PB-361 (6): Delete from server… deletes the call's files too in a project kept on the server
    expect(old.contains("files: serverFiles(for: t), userID: owner"), "PB-361: Delete from server… passes the call's files")
    expect(old.contains("case .busy: return L(\"call.delete.serverBusy\")") && !old.contains("guard !running.contains(t) else { return nil }"),
           "PB-6 T7c: Delete from server… says a sync is running instead of a quiet nil")

    let step = read("CallDeleteServerStep.swift")
    expect(step.contains("if Thread.isMainThread { return .failed(\"main thread\") }"), "PB-6 T7c: the server step refuses on the main thread")
    expect(step.contains("files: files, userID: ids.serverUserID") && step.contains("let files = await filesToDelete(ids)"),
           "PB-361: the sheet's server step passes the call's files from the journal")
    expect(step.contains("CallSyncService.shared.deleteServerCopy(callID: ids.serverCallID, orgID: ids.serverOrgID, statePath: ids.serverStatePath,")
           && step.contains("userID: ids.serverUserID"), "PB-6 T7c: the server step uses the journal's ids and user, never the state file")
    expect(step.contains("stop.set()") && step.contains("return .failed(CallDeleteServer.timedOut)"),
           "PB-6 T7c: a step that stops waiting marks the run abandoned")

    let src = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
    let tree = MainThreadCallGraph.sources(root: src)
    let decls = MainThreadCallGraph.index(sources: tree)
    func label(_ d: MainThreadCallGraph.Decl) -> String { (d.owner.isEmpty ? "" : d.owner + ".") + d.name }
    for name in ["CallDeleteServerStep.run", "CallDeleteServer.run"] {
        expect(decls.contains { label($0) == name && !$0.nested }, "PB-6 T7c: the guard indexes \(name)")
    }
    // fix round 2: `io.x(` has an unknown receiver, so the guard resolves it to every function named x; the IO members
    // that pass that filter must name no function of the app (`claim` matched NotionAuth.claim, a false path)
    // PB-361: the members of `FilesIO` the same way
    for member in ["claimCall", "release", "abandoned", "serverProject", "readObjects", "holdUploadPass", "freeUploadPass"] {
        expect(!decls.contains { $0.name == member }, "PB-6 T7c: no function of the app is named \(member) (the IO member would alias it)")
    }
    for h in MainThreadCallGraph.hits(sources: tree, roots: ["CallDeleteServerStep.run", "CallDeleteServer.run"]) {
        expect(false, "PB-6 T7c: \(h.root) touches the file system on the main thread: \(h.path)")
    }
}

/// PB-361: Delete everywhere in a project kept on the server (M2, M3) also deletes the call's files there. The file kinds
/// of a call (the `.work` archive `<call folder>/<key>.work.zip`, the brief) carry no call id, so DELETE /v1/calls/{id}
/// alone left them, every revision. Fails on the code before PB-361: `IO.files`, `ServerCallFiles` and the listing did
/// not exist and the one DELETE was reported deleted. Fake server with a paged `GET /v1/objects`, real state files.
func callDeleteServerFilesPB361() async {
    let fm = FileManager.default
    let dir = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("pb361-\(UUID().uuidString)")
    defer { try? fm.removeItem(at: dir) }
    try? fm.createDirectory(at: dir, withIntermediateDirectories: true)
    let team = "11111111-1111-1111-1111-111111111111", personal = "22222222-2222-2222-2222-222222222222"
    let callID = "33333333-3333-3333-3333-333333333333", projectID = "44444444-4444-4444-4444-444444444444"
    let key = "2026-12-24-1000-acme-sync", folder = "2026-12-24-acme-sync"
    let me = PacenoteServer.Me(email: "mike@example.com", name: "Mike",
                               orgs: [PacenoteServer.Org(id: personal, name: "Mike", kind: "personal", role: "owner", plan: "solo"),
                                      PacenoteServer.Org(id: team, name: "Acme", kind: "team", role: "member", plan: "team")],
                               userID: "u-mike")

    struct Offline: Error {}
    /// The fake server: the project's objects (two per page), the call's DELETE and every object's DELETE.
    final class Server: @unchecked Sendable {
        let lock = NSLock()
        var rows: [[String: Any]] = []
        var gone = Set<String>()
        var callStatus = 204
        var objectStatus: [String: Int] = [:]
        var failPage: Int?
        var badBody = false, sameCursor = false, holdOK = true
        var offlineList = false, offlineObjects = false
        var sent: [String] = [], gets: [String] = []
        var claimed = 0, released = 0, holds = 0, frees = 0
        let projectID: String
        let me: PacenoteServer.Me
        init(projectID: String, me: PacenoteServer.Me) { self.projectID = projectID; self.me = me }
        func row(_ id: String, _ rel: String?, owner: String = "u-mike", call: String? = nil) {
            var r: [String: Any] = ["object_id": id, "owner_id": owner, "state": "confirmed", "kind": "x"]
            if let rel = rel { r["rel_path"] = rel }
            if let call = call { r["call_id"] = call }
            rows.append(r)
        }
        func list(_ path: String) -> (Int, Data) {
            lock.withLock { () -> (Int, Data) in
                gets.append(path)
                guard path.contains("project_id=" + projectID) && path.contains("current_only=false") else { return (400, Data()) }
                let start = path.components(separatedBy: "cursor=").dropFirst().first.flatMap { Int($0) } ?? 0
                if failPage == start / 2 { return (503, Data()) }
                if badBody { return (200, Data("{}".utf8)) }
                let live = rows.filter { !gone.contains($0["object_id"] as? String ?? "") }
                let page = Array(live.dropFirst(start).prefix(2))
                var body: [String: Any] = ["items": page]
                if sameCursor { body["next_cursor"] = "2" } else if start + 2 < live.count { body["next_cursor"] = String(start + 2) }
                return (200, (try? JSONSerialization.data(withJSONObject: body)) ?? Data())
            }
        }
        func send(_ path: String) -> (Int, String) {
            lock.withLock { () -> (Int, String) in
                sent.append("DELETE " + path)
                if path.hasPrefix("/v1/calls/") { return (callStatus, "") }
                let id = String(path.dropFirst("/v1/objects/".count))
                if let s = objectStatus[id] { if s != 500 { gone.insert(id) }; return (s, "") }
                guard rows.contains(where: { $0["object_id"] as? String == id }) else { return (404, "") }
                return gone.insert(id).inserted ? (204, "") : (410, "")
            }
        }
        func io(files: ServerCallFiles?, abandoned: @escaping () -> Bool = { false }) -> CallDeleteServer.IO {
            let f = files.map { m in
                CallDeleteServer.FilesIO(files: m, serverProject: { self.projectID },
                                         readObjects: { path in
                                             if self.lock.withLock({ self.offlineList }) { throw Offline() }
                                             return self.list(path)
                                         },
                                         holdUploadPass: { self.lock.withLock { () -> Bool in if self.holdOK { self.holds += 1 }; return self.holdOK } },
                                         freeUploadPass: { self.lock.withLock { self.frees += 1 } })
            }
            return CallDeleteServer.IO(
                claimCall: { self.lock.withLock { () -> Bool in self.claimed += 1; return true } },
                release: { self.lock.withLock { self.released += 1 } },
                me: { self.me },
                send: { path in
                    if path.hasPrefix("/v1/objects/") && self.lock.withLock({ self.offlineObjects }) { throw Offline() }
                    return self.send(path)
                },
                abandoned: abandoned, files: f)
        }
        var objectDeletes: [String] {
            lock.withLock { sent.filter { $0.hasPrefix("DELETE /v1/objects/") }.map { String($0.dropFirst("DELETE /v1/objects/".count)) } }
        }
    }
    let files = ServerCallFiles(key: key, folder: folder)
    /// The project: this call's revisions, transcript, recording and brief, and what must stay.
    func project(_ s: Server) {
        s.row("obj-arch1", "live/\(folder)/\(key).work.zip")                    // the archive, two revisions
        s.row("obj-arch2", "live/\(folder)/\(key).work.zip")
        s.row("obj-brief", "live/\(folder)/\(key).brief.md")
        s.row("obj-tr", "live/\(folder)/\(key).md", call: callID)
        s.row("obj-rec", "video/\(key).recording.mp4", call: callID)
        s.row("obj-other", "live/\(folder)/2026-12-24-1500-acme-sync.work.zip")   // another call of the same folder
        s.row("obj-otherbrief", "live/\(folder)/2026-12-24-1500-acme-sync.brief.md")
        s.row("obj-prefix", "live/2026-12-24-acme-sync-review/\(key)-review.work.zip")   // a call whose stem starts with this one
        s.row("obj-prefixflat", "live/\(key)-review.brief.md")
        s.row("obj-prefixrec", "video/\(key)-review.recording.mp4")
        s.row("obj-prep", "live/\(folder)/prep-\(key).sheet.md")                // the preparation
        s.row("obj-web", "live/\(folder)/.work/web/example.com/example-com-pricing.txt")
        s.row("obj-own", "docs/plan.md")                                        // project files
        s.row("obj-ownlive", "live/\(folder)/handout.pdf")
        s.row("obj-nopath", nil)
        s.row("obj-emily", "live/\(folder)/\(key).work.zip", owner: "u-emily")  // a colleague's at the same path
    }
    let mine: Set<String> = ["obj-arch1", "obj-arch2", "obj-brief", "obj-tr", "obj-rec"]
    func statePath(_ name: String) -> String { dir.appendingPathComponent(name + ".sync.json").path }
    func putState(_ path: String) {
        var st = CallSync.State(); st.callID = callID; st.orgID = team; st.hashes = ["call": "abc"]
        _ = st.save(path)
    }
    func run(_ s: Server, _ p: String, files f: ServerCallFiles?, abandoned: @escaping () -> Bool = { false }) async -> ServerDeleteOutcome {
        await CallDeleteServer.run(callID: callID, orgID: team, userID: "u-mike", statePath: p, io: s.io(files: f, abandoned: abandoned))
    }

    // (1, 2) every revision of this call's files goes; another call, a prefix stem, a prep, project files and a colleague stay
    var s = Server(projectID: projectID, me: me); project(s)
    var p = statePath("whole"); putState(p)
    var o = await run(s, p, files: files)
    expect(o.result == .deleted && Set(s.objectDeletes) == mine && s.objectDeletes.count == mine.count,
           "PB-361: every revision of the call's files is deleted, nothing else: \(o.result) \(s.objectDeletes)")
    expect(s.sent.first == "DELETE /v1/calls/\(callID)?org_id=\(team)", "PB-361: the call's DELETE comes first: \(s.sent.first ?? "")")
    expect(CallSync.State.load(p)?.removed == true, "PB-361: removed is written once the files are gone too")
    expect(s.gets.count >= 2 && s.gets.allSatisfy { $0.hasPrefix("/v1/objects?project_id=\(projectID)&current_only=false") },
           "PB-361: the project is listed with every revision, on every page: \(s.gets)")
    expect(s.gets.contains { $0.contains("cursor=") }, "PB-361: the listing follows next_cursor")
    expect(s.holds == 1 && s.frees == 1 && s.claimed == 1 && s.released == 1, "PB-361: the upload pass is held and freed once")
    expect(CallDeleteServer.callRows([CallDeleteServer.ObjectRow(objectID: "x", ownerID: "u-mike", callID: "",
                                                                 relPath: "../live/\(folder)/\(key).md", state: "confirmed")],
                                     files: files, callID: callID, ownerID: "u-mike").isEmpty,
           "PB-361: a path that leaves the project folder never matches")

    // the flat layout (no call folder): the call's files in live/ and video/, another call's stay
    let flat = ServerCallFiles(key: key, folder: "")
    expect(flat.owns("live/\(key).work.zip") && flat.owns("live/\(key).app.brief.md") && flat.owns("video/\(key).recording-2.m4a")
           && !flat.owns("live/\(key)-review.work.zip") && !flat.owns("live/\(folder)/\(key).work.zip") && !flat.owns("live/prep-\(key).brief.md"),
           "PB-361: the flat layout matches by stem in live/ and video/ only")
    expect(files.owns("live/\(folder)/.work/\(key).speakers.json") && !files.owns("live/\(folder)/.work/2026-12-24-1500-acme-sync.speakers.json"),
           "PB-361: the call folder's .work/ matches by stem")

    // (3) a listing that is not whole is a failure: a failed page 2, a body that is not a list, a cursor seen before
    let partial: [(String, (Server) -> Void)] = [("page2", { $0.failPage = 1 }), ("body", { $0.badBody = true }),
                                                ("cursor", { $0.sameCursor = true })]
    for (name, set) in partial {
        s = Server(projectID: projectID, me: me); project(s); set(s)
        p = statePath("list-" + name); putState(p)
        o = await run(s, p, files: files)
        expect(o.result == .failed(CallDeleteServer.listIncomplete) && CallSync.State.load(p)?.removed != true && s.objectDeletes.isEmpty,
               "PB-361: an incomplete listing (\(name)) fails and says nothing deleted: \(o.result)")
        expect(s.holds == s.frees && s.claimed == s.released, "PB-361: the hold and the claim are given back (\(name))")
    }

    // (3) offline while listing or while deleting a revision: failed, removed not written, the hold given back
    for (name, listing) in [("list", true), ("objects", false)] {
        s = Server(projectID: projectID, me: me); project(s)
        if listing { s.offlineList = true } else { s.offlineObjects = true }
        p = statePath("offline-" + name); putState(p)
        o = await run(s, p, files: files)
        var failed = false
        if case .failed = o.result { failed = true }
        expect(failed && o.result.step != .deleted && CallSync.State.load(p)?.removed != true && s.holds == 1 && s.frees == 1,
               "PB-361: offline (\(name)) fails with Retry and never says deleted: \(o.result)")
    }

    // (3) an object DELETE that fails is a failure; a second run finishes with the call already 410 and its state in the Trash
    s = Server(projectID: projectID, me: me); project(s); s.objectStatus["obj-arch2"] = 500
    p = statePath("retry"); putState(p)
    o = await run(s, p, files: files)
    expect(o.result == .failed(CallDeleteServer.filesLeft) && CallSync.State.load(p)?.removed != true,
           "PB-361: a revision not deleted fails the step, never deleted: \(o.result)")
    try? fm.removeItem(atPath: p)                       // the Local step moved the call's files to the Trash
    s.objectStatus = [:]; s.callStatus = 410; s.sent = []
    o = await run(s, p, files: files)
    expect(o.result == .deleted && s.objectDeletes.contains("obj-arch2") && !fm.fileExists(atPath: p) && o.state == .notThere,
           "PB-361: a second run after the call is 410 deletes the rest and creates no state file: \(o.result) \(s.objectDeletes)")
    s.sent = []
    o = await run(s, p, files: files)
    expect(o.result == .alreadyGone && s.objectDeletes.isEmpty, "PB-361: a third run finds nothing left: \(o.result)")

    // 404 and 410 on an object count as done
    s = Server(projectID: projectID, me: me); project(s); s.objectStatus = ["obj-arch1": 404, "obj-brief": 410]
    p = statePath("gone"); putState(p)
    o = await run(s, p, files: files)
    expect(o.result == .deleted && CallSync.State.load(p)?.removed == true, "PB-361: 404 and 410 on an object are done: \(o.result)")

    // (3) the time limit: nothing is sent, the step fails
    s = Server(projectID: projectID, me: me); project(s)
    p = statePath("late"); putState(p)
    o = await run(s, p, files: files, abandoned: { true })
    expect(o.result == .failed(CallDeleteServer.timedOut) && s.sent.isEmpty && s.holds == s.frees,
           "PB-361: an abandoned run sends nothing: \(o.result)")

    // (4) an upload pass that keeps running: no DELETE at all, the step fails with Retry
    s = Server(projectID: projectID, me: me); project(s); s.holdOK = false
    p = statePath("busy"); putState(p)
    o = await run(s, p, files: files)
    expect(o.result == .failed(CallDeleteServer.uploadRunning) && s.sent.isEmpty && s.gets.isEmpty && s.frees == 0 && s.claimed == s.released,
           "PB-361: while an upload pass runs nothing is deleted: \(o.result)")

    // (5) M1: the one DELETE of the call, no listing, no object DELETE, no hold
    s = Server(projectID: projectID, me: me); project(s)
    p = statePath("m1"); putState(p)
    o = await run(s, p, files: nil)
    expect(o.result == .deleted && s.sent == ["DELETE /v1/calls/\(callID)?org_id=\(team)"] && s.gets.isEmpty && s.holds == 0,
           "PB-361: a project on this Mac sends the one request as before: \(s.sent) \(s.gets)")

    // the journal: the match from the transcript, kept for a Retry; an old journal without the fields still decodes
    let t = "/Users/example/Projects/acme/live/\(folder)/\(key).md"
    let fromState = ServerCallFiles.of(statePath: CallSync.statePath(transcript: t))
    expect(ServerCallFiles.of(transcript: t) == files && fromState == files,
           "PB-361: key and folder from the transcript and from its state path: \(String(describing: fromState))")
    expect(ServerCallFiles.of(transcript: "/Users/example/Projects/acme/live/\(key).md") == flat, "PB-361: a flat call has no folder")
    expect(ServerCallFiles.of(transcript: "/Users/example/Downloads/\(key).md") == nil, "PB-361: a file outside a live/ is not matched")
    var ids = DeleteIDs(); ids.serverStatePath = CallSync.statePath(transcript: t)
    let on = CallDeleteServer.journalFiles(ids, transcript: t, project: "acme", mode: .server)
    expect(on.serverFilesOn && on.serverProject == "acme" && CallDeleteServer.serverFiles(on) == files && !CallDeleteServer.journalBeforeFiles(on),
           "PB-361: the journal keeps the mode, the project and the match")
    let off = CallDeleteServer.journalFiles(ids, transcript: t, project: "acme", mode: .local)
    expect(!off.serverFilesOn && !CallDeleteServer.journalBeforeFiles(off), "PB-361: an M1 journal says no files and is not an old one")
    let back = (try? JSONEncoder().encode(on)).flatMap { try? JSONDecoder().decode(DeleteIDs.self, from: $0) }
    expect(back == on, "PB-361: the file fields survive the journal")
    let oldJSON = #"{"serverCallID":"\#(callID)","serverStatePath":"\#(ids.serverStatePath)"}"#
    let old = try? JSONDecoder().decode(DeleteIDs.self, from: Data(oldJSON.utf8))
    expect(old.map { CallDeleteServer.journalBeforeFiles($0) } == true && old.flatMap { CallDeleteServer.serverFiles($0) } == files,
           "PB-361: an old journal decodes and matches by its state path")
}
