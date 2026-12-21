import Foundation
import LiveTipsCore

/// PB-212: HubSpot safe mode on the fake HubSpot. With it on the client sends zero writes (task create, tick, note,
/// the call delete step) until a Confirm, reads go as before; Confirm sends a write once, also after a restart; Skip
/// sends nothing; with it off the writes go as today. And the default: on for a new install, off for an existing writer.
/// The fake with a Call search that finds nothing (the Call step searches by the Pacenote call id after a 404).
final class SafeModeCallSearch: CRMTransport {
    let inner: FakeHubSpotTasks
    var notes = 0
    init(_ inner: FakeHubSpotTasks) { self.inner = inner }
    func send(_ method: String, _ path: String, _ body: [String: Any]?) async throws -> (Int, [String: Any], [String: String]) {
        if method == "POST" && path == "/crm/v3/objects/calls/search" { return (200, ["results": [[String: Any]]()], [:]) }
        // fix round 1: a note gets an id and HubSpot's revision, as HubSpot answers a create
        if method == "POST" && path == "/crm/v3/objects/notes" {
            inner.log.append("POST /crm/v3/objects/notes"); notes += 1
            return (201, ["id": "N\(notes)", "updatedAt": "2026-12-18T10:00:00Z"], [:])
        }
        return try await inner.send(method, path, body)
    }
}

@MainActor
func hubSpotSafeModeChecks() async {
    let dir = NSTemporaryDirectory() + "pb212-" + UUID().uuidString
    let folder = dir + "/live"
    try? FileManager.default.createDirectory(atPath: folder, withIntermediateDirectories: true)
    let queuePath = dir + "/state/hubspot-safe-mode.json"
    let hs = FakeHubSpotTasks()
    hs.tasks = ["1": ["hs_task_subject": "Send the pricing sheet", "hs_task_status": "NOT_STARTED", "hubspot_owner_id": "9"]]
    hs.assoc = ["1": ["deals:D1"]]
    hs.tasks["77"] = ["hs_call_external_id": "pacenote-orbit-key"]  // the fake keeps every object in one map: Call 77
    let queue = HubSpotSafeMode(path: queuePath)
    func callConnector() -> HubSpotConnector {
        let c = HubSpotConnector(transport: SafeModeCallSearch(hs), ownerId: "9", sleep: { _ in })
        if safeOn { c.safeMode = queue }
        return c
    }
    var safeOn = true
    func connector() -> HubSpotConnector {
        let c = HubSpotConnector(transport: hs, ownerId: "9", sleep: { _ in })
        if safeOn { c.safeMode = queue }
        return c
    }
    var settings = CRMTasksSettings(); settings.enabled = true
    let flow = CRMTaskFlow(cachePath: dir + "/state/hubspot-tasks.json", connected: { true }, connector: { connector() },
                           settings: { settings }, matchingOwner: { "9" }, items: { CommitmentRegister.load(folder: folder) },
                           sleep: { _ in })
    func item(_ id: String) -> Commitment? { CommitmentRegister.load(folder: folder).first { $0.id == id } }

    // 1. safe mode on: reads go, nothing that changes HubSpot is sent
    await flow.sync()
    expect(flow.shown.map(\.id) == ["1"] && hs.log.contains("POST /crm/v3/objects/tasks/search"), "pb212: reads work in safe mode")
    let t1 = flow.tasks.first { $0.id == "1" }!
    await flow.tick(t1)?.value
    let a = CommitmentRegister.add(folder: folder, text: "Share the security review", project: "orbit", title: "Orbit",
                                   call: "2026-12-18-1000-orbit.md") ?? ""
    let added = await flow.add(item(a)!, properties: CRMTasks.newTask(settings, title: "Share the security review",
                                                                        due: Date(timeIntervalSince1970: 1_790_000_000), body: "From the call Orbit"),
                               refs: [CRMRef("deals", "D1")], linkPortal: "111")
    let note = connector()
    var noteError: CRMError?
    do { _ = try await note.createNote(text: "Summary of the call", associations: [CRMRef("deals", "D1")]) } catch { noteError = error as? CRMError }
    // a second Apply of the same note a moment later (another hs_timestamp) is still one held note
    try? await Task.sleep(nanoseconds: 1_100_000_000)
    _ = try? await connector().createNote(text: "Summary of the call", associations: [CRMRef("deals", "D1")])
    var deal: CRMError?
    do { _ = try await connector().restoreDeal(id: "D1", fields: ["dealstage": "won"]) } catch { deal = error as? CRMError }
    var ids = DeleteIDs(); ids.hubspotCallID = "77"; ids.hubspotPortalID = "111"; ids.hubspotCallKey = "orbit-key"
    let step = await CallDeleteHubSpot.run(ids: ids, connector: callConnector())
    // a second Add of the same item on another day (another due date) is still one held task
    _ = await flow.add(item(a)!, properties: CRMTasks.newTask(settings, title: "Share the security review",
                                                              due: Date(timeIntervalSince1970: 1_790_500_000), body: "From the call Orbit"),
                       refs: [CRMRef("deals", "D1")], linkPortal: "111")
    expect(hs.writes().isEmpty, "pb212: safe mode on, the client sends zero writes (\(hs.writes()))")
    expect(added == nil && item(a)?.crmTask == "" && hs.tasks["1"]?["hs_task_status"] == "NOT_STARTED", "pb212: nothing changed in HubSpot or the link")
    expect(noteError?.scope == HubSpotSafeMode.heldScope && deal?.scope == HubSpotSafeMode.blockedScope, "pb212: a note is held, a deal write is refused")
    expect(step == .failed(queue.heldMessage), "pb212: the call delete step waits for the person")
    let kinds = queue.pending.map(\.kind)
    expect(kinds.sorted() == ["call.delete", "note", "task.create", "task.update"], "pb212: the four writes wait for Confirm (\(kinds))")
    expect(queue.pending.first { $0.kind == "task.create" }?.subject == "Share the security review"
           && queue.pending.first { $0.kind == "note" }?.subject == "", "pb212: a task shows its subject, a note never its text")
    await flow.tick(flow.tasks.first { $0.id == "1" }!)?.value
    expect(queue.pending.filter { $0.kind == "task.update" }.count == 1 && hs.writes().isEmpty, "pb212: the same write held twice stays one")

    // 2. Confirm sends one write once; the new task links its item; a second Confirm sends nothing
    let create = queue.pending.first { $0.kind == "task.create" }!
    let ungated = HubSpotConnector(transport: hs, ownerId: "9", sleep: { _ in })
    let sent = try? await ungated.confirmHeld(create.id, queue: queue)
    expect(hs.writes() == ["POST /crm/v3/objects/tasks"], "pb212: Confirm sends exactly the held write")
    let newId = sent.map { ($0.answer["id"] as? String) ?? "" } ?? ""
    flow.linkConfirmed(create, taskId: newId)
    expect(!newId.isEmpty && item(a)?.crmTask == newId, "pb212: the confirmed task links its item")
    let again = try? await ungated.confirmHeld(create.id, queue: queue)
    expect(again == nil && hs.writes().count == 1, "pb212: a write is never sent twice")

    // 3. after a restart the queue is still there; Confirm there sends once, Skip sends nothing
    let restarted = HubSpotSafeMode(path: queuePath)
    let reread = await restarted.current()
    expect(reread.map(\.kind).sorted() == ["call.delete", "note", "task.update"] && restarted.pending == reread, "pb212: the queue survives a restart")
    let tick = reread.first { $0.kind == "task.update" }!
    _ = try? await ungated.confirmHeld(tick.id, queue: restarted)
    _ = try? await ungated.confirmHeld(tick.id, queue: HubSpotSafeMode(path: queuePath))
    expect(hs.writes().filter { $0 == "PATCH /crm/v3/objects/tasks/1" }.count == 1 && hs.tasks["1"]?["hs_task_status"] == "COMPLETED",
           "pb212: a confirmed tick goes out once across restarts")
    let held = restarted.pending.first { $0.kind == "note" }!
    let mark = hs.writes().count
    let skipped = await restarted.skip(held.id)
    let afterSkip = await HubSpotSafeMode(path: queuePath).current()
    expect(skipped && afterSkip.map(\.kind) == ["call.delete"] && hs.writes().count == mark, "pb212: Skip drops the write and sends nothing")
    let del = restarted.pending.first!
    expect(del.context["portal"] == "111", "pb212: a held write keeps the portal it was meant for")
    hs.portalId = "222"
    let other = try? await ungated.confirmHeld(del.id, queue: restarted)
    expect(other == nil && hs.writes().count == mark && restarted.pending.map(\.id) == [del.id], "pb212: Confirm sends nothing to another portal")
    hs.portalId = "111"
    _ = try? await ungated.confirmHeld(del.id, queue: restarted)
    expect(restarted.pending.isEmpty && hs.writes().last == "DELETE /crm/v3/objects/calls/77" && hs.tasks["77"] == nil, "pb212: a confirmed delete is sent")
    let retried = await CallDeleteHubSpot.run(ids: ids, connector: callConnector())
    expect(retried == .alreadyGone && restarted.pending.isEmpty && hs.writes().count == mark + 1,
           "pb212: Retry of the call delete step after its Confirm finishes, nothing held again")

    // 3b. fix round 1: a note and a task row held by Apply keep their call; Confirm writes that call's sync log line,
    // so Delete call lists them (and the log's Undo finds them); a write held without a call gets no call; a call
    // deleted while its note waited gets nothing
    let stem = folder + "/2026-12-18-1100-orbit"
    FileManager.default.createFile(atPath: stem + ".md", contents: Data("# Orbit".utf8))
    let q2 = HubSpotSafeMode(path: queuePath)
    let net = SafeModeCallSearch(hs)
    let apply = HubSpotConnector(transport: net, ownerId: "9", sleep: { _ in }); apply.safeMode = q2
    let hold = ["stem": stem, "portal": "111", "source": "click"]
    _ = try? await HubSpotHold.$context.withValue(hold) { try await apply.createNote(text: "Summary of the call", associations: [CRMRef("deals", "D1")]) }
    _ = try? await HubSpotHold.$context.withValue(hold) { try await apply.createTask(subject: "Send the proposal", due: nil, associations: []) }
    _ = try? await apply.createNote(text: "Another summary", associations: [])
    let gone = folder + "/2026-12-17-0900-orbit"
    _ = try? await HubSpotHold.$context.withValue(["stem": gone, "portal": "111"]) { try await apply.createNote(text: "Old summary", associations: []) }
    let held3 = await q2.current()
    let ofCall = held3.filter { $0.context["stem"] == stem }
    expect(ofCall.map(\.kind).sorted() == ["note", "task.create"] && held3.filter { $0.context["stem"] == nil }.count == 1
           && hs.writes().count == mark + 1, "pb212 r1: Apply's held note and task keep their call, nothing else does, nothing sent")
    let confirmer = HubSpotConnector(transport: net, ownerId: "9", sleep: { _ in })
    var logged: [Bool] = []
    for w in ofCall { if let r = try? await confirmer.confirmHeld(w.id, queue: q2) { logged.append(r.logged) } }
    let log = CRMSyncLog.load(path: CRMSyncLog.path(stem: stem))
    let listed = CallDelete.hubspotExtras(log, connected: "111")
    let noteRow = listed.first { $0.type == "notes" }
    expect(logged == [true, true] && hs.writes().count == mark + 3, "pb212 r1: both confirmed writes are sent once and logged")
    expect(noteRow?.id == "N1" && noteRow?.portal == "111" && noteRow?.revision == "2026-12-18T10:00:00Z" && noteRow?.name == ""
           && listed.contains { $0.type == "tasks" && !$0.id.isEmpty && $0.name == "Send the proposal" },
           "pb212 r1: Delete call lists the confirmed note and task (\(listed.map { $0.type + "/" + $0.id }))")
    let logText = (try? String(contentsOfFile: CRMSyncLog.path(stem: stem), encoding: .utf8)) ?? ""
    expect(!logText.isEmpty && !logText.contains("Summary of the call"), "pb212 r1: the sync log never holds the note's text")
    let oldNote = held3.first { $0.context["stem"] == gone }!
    let refused = try? await confirmer.confirmHeld(oldNote.id, queue: q2)
    let afterGone = await q2.current()
    expect(refused == nil && hs.writes().count == mark + 3 && !afterGone.contains { $0.id == oldNote.id }
           && !FileManager.default.fileExists(atPath: CRMSyncLog.path(stem: gone)),
           "pb212 r1: a held note of a deleted call is dropped on Confirm, nothing sent, no log made")
    for w in afterGone { _ = await q2.skip(w.id) }
    // and Apply in Update HubSpot holds its note and its task row with the call (source: the app target)
    let appDir = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("LiveTips")
    let crmFlow = (try? String(contentsOf: appDir.appendingPathComponent("CRMFlow.swift"), encoding: .utf8)) ?? ""
    expect(crmFlow.contains("let hold = [\"stem\": base, \"portal\": l.portalId, \"source\": source]")
           && crmFlow.components(separatedBy: "HubSpotHold.$context.withValue(hold)").count - 1 == 2,
           "pb212 r1: Apply's note and task row are held with their call")
    // and Confirm of a call's note or task first asks the Delete call ledger (a delete running or done sends nothing)
    let settingsSrc = (try? String(contentsOf: appDir.appendingPathComponent("HubSpotTasksSettings.swift"), encoding: .utf8)) ?? ""
    let gateAt = settingsSrc.range(of: "CallWriteGate.extrasDecision(file: stem, system: .hubspot).allows")
    let sendAt = settingsSrc.range(of: "try await hs.confirmHeld(w.id, queue: queue)")
    expect(gateAt != nil && sendAt != nil && gateAt!.lowerBound < sendAt!.lowerBound,
           "pb212 r1: Confirm of a call's held create checks the Delete call ledger before it sends")

    // 4. safe mode off: the writes go as today
    safeOn = false
    let before = hs.writes().count
    let b = CommitmentRegister.add(folder: folder, text: "Book the demo", project: "orbit", title: "Orbit", call: "2026-12-18-1000-orbit.md") ?? ""
    let made = await flow.add(item(b)!, properties: CRMTasks.newTask(settings, title: "Book the demo", due: Date(timeIntervalSince1970: 1_790_000_000), body: ""),
                              refs: [], linkPortal: "111")
    let left = await HubSpotSafeMode(path: queuePath).current()
    expect(made?.created == true && hs.writes().count == before + 1 && left.isEmpty, "pb212: safe mode off, behaviour is unchanged")

    // 5. the default: on for a new install, off for settings that already tested a HubSpot key
    func decoded(_ json: String) -> Bool? { (try? JSONDecoder().decode(CRMSettings.self, from: Data(json.utf8)))?.safeMode }
    expect(CRMSettings().safeMode && decoded("{}") == true, "pb212: on for a new install")
    expect(decoded("{\"lastTest\":\"2026-12-01T10:00:00Z\"}") == false, "pb212: off for an existing HubSpot writer")
    expect(decoded("{\"lastTest\":\"2026-12-01T10:00:00Z\",\"safeMode\":true}") == true && decoded("{\"safeMode\":false}") == false,
           "pb212: a saved choice is kept")
    try? FileManager.default.removeItem(atPath: dir)
}
