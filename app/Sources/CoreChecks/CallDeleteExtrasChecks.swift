import Foundation
import LiveTipsCore

/// PB-6 T8: the pages and activities made from the call (D2), listed without network from `.notion.json` and
/// `.crm-log.json` (spec docs/specs/PB-6-delete-call-everywhere.md, 4.1 Extras, 4.3 journal; test 15).
func callDeleteExtrasPB6() {
    let t0 = Date(timeIntervalSince1970: 1_796_000_000)

    // MARK: Notion: decisions and risks from .notion.json, name = the key as the file has it
    let notionJSON = """
    {"decisions": {"ship the beta on friday": {"id": "page-decision-1", "url": "https://www.notion.so/d1"},
                   "keep the old pricing": {"id": "", "url": ""}},
     "risks": {"mike may leave the project": {"id": "page-risk-1", "url": "https://www.notion.so/r1"}},
     "tasks": {"send the deck to emily": {"id": "page-task-1", "url": "https://www.notion.so/t1"}}}
    """
    let n = CallDelete.notionExtras(Data(notionJSON.utf8))
    expect(n.map(\.type) == ["decisions", "decisions", "risks"] && n.allSatisfy { $0.system == .notion },
           "PB-6 T8: Notion decisions and risks are listed, tasks are not: \(n.map(\.type))")
    expect(n.map(\.name) == ["keep the old pricing", "ship the beta on friday", "mike may leave the project"],
           "PB-6 T8: Notion items are named by the key of the file: \(n.map(\.name))")
    expect(n.first { $0.name == "ship the beta on friday" }?.url == "https://www.notion.so/d1"
           && n.first { $0.name == "ship the beta on friday" }?.id == "page-decision-1", "PB-6 T8: the id and url of a page are kept")
    expect(CallDelete.notionExtras(nil).isEmpty && CallDelete.notionExtras(Data("not json".utf8)).isEmpty
           && CallDelete.notionExtras(Data("{}".utf8)).isEmpty, "PB-6 T8: no file or a damaged one lists no Notion page")

    // MARK: HubSpot: created, ok, not undone tasks, notes, meetings and contacts, the latest line per object
    func line(_ o: String, _ a: String, _ id: String, _ s: TimeInterval, ok: Bool = true, undone: Bool = false,
              label: String = "", portal: String = "500", rev: String = "r") -> CRMSyncEntry {
        var e = CRMSyncEntry(at: t0.addingTimeInterval(s), object: o, action: a, source: "click", hubspotId: id, ok: ok,
                             revision: rev, portal: portal, label: label)
        e.undone = undone
        return e
    }
    let written: [CRMSyncEntry] = [
        line("calls", "create", "C1", 0),                                   // the Call: the hubspot place, never an extra
        line("deals", "update", "D1", 1),                                   // an update of a deal
        line("meetings", "update", "M0", 2),                                // a Meeting the PM picked
        line("meetings", "create", "M1", 3, label: "Weekly sync with Mike"),
        line("companies", "create", "CO1", 4),
        line("leads", "create", "L1", 5),
        line("emails", "create", "E1", 6),
        line("tasks", "create", "T1", 7, label: "Send the deck to Emily"),
        line("tasks", "create", "T2", 8, label: "Book the demo"),           // undone below, the way the log records it
        line("tasks", "create", "T3", 10, ok: false),                       // a failed create
        line("notes", "create", "N1", 11, rev: ""),                         // written before the label field: type and date
        line("contacts", "create", "P1", 12, label: "Emily Clark"),
        line("contacts", "update", "P1", 13),                               // updated later: still the one Pacenote made
        line("tasks", "create", "T4", 14, undone: true, label: "Old task"),
        line("contacts", "create", "P2", 15, label: "Mike Brown", portal: "777"),
    ]
    let log = CRMSyncLog.withUndo(written, object: "tasks", hubspotId: "T2", error: nil, source: "click", now: t0.addingTimeInterval(9))
    expect(log.first { $0.hubspotId == "T2" && $0.action == "create" }?.undone == true, "PB-6 T8: (fixture) Undo marks the task's create line")
    let h = CallDelete.hubspotExtras(log)
    let ids = h.map(\.id)
    expect(Set(ids) == ["M1", "T1", "N1", "P1", "P2"], "PB-6 T8: only created, ok, not undone tasks, notes, meetings and contacts: \(ids)")
    expect(!ids.contains("C1") && !ids.contains("D1") && !ids.contains("M0") && !ids.contains("CO1") && !ids.contains("L1") && !ids.contains("E1"),
           "PB-6 T8: no Call, deal update, picked Meeting, company, lead or Email")
    expect(h.allSatisfy { $0.system == .hubspot }, "PB-6 T8: HubSpot items are of the HubSpot system")
    let p1 = h.first { $0.id == "P1" }
    expect(p1?.name == "Emily Clark" && p1?.type == "contacts" && p1?.revision == "r" && p1?.portal == "500",
           "PB-6 T8: a contact created and updated later is listed by its create line")
    let n1 = h.first { $0.id == "N1" }
    expect(n1?.name == "" && n1?.type == "notes" && n1?.at == t0.addingTimeInterval(11),
           "PB-6 T8: a line with no label is shown by its type and date")
    expect(h.first { $0.id == "M1" }?.name == "Weekly sync with Mike" && h.first { $0.id == "T1" }?.name == "Send the deck to Emily",
           "PB-6 T8: labels name the items")
    // a later create of the same object (made again after an Undo) is the one listed
    let undoneFirst = CRMSyncLog.withUndo([line("tasks", "create", "T9", 0, label: "First")], object: "tasks", hubspotId: "T9", error: nil,
                                          source: "click", now: t0.addingTimeInterval(1))
    let again = CallDelete.hubspotExtras(undoneFirst + [line("tasks", "create", "T9", 2, label: "Again")])
    expect(again.map(\.name) == ["Again"], "PB-6 T8: the latest create of an object is listed: \(again.map(\.name))")
    // an Undo of a later update leaves the object Pacenote created (its create line is not undone): still listed
    let updUndone = CRMSyncLog.withUndo([line("contacts", "create", "P5", 0, label: "Emily Clark"),
                                         line("contacts", "update", "P5", 1)], object: "contacts", hubspotId: "P5", error: nil,
                                        source: "click", now: t0.addingTimeInterval(2))
    expect(CallDelete.hubspotExtras(updUndone).map(\.id) == ["P5"], "PB-6 T8: an undone update does not hide the contact Pacenote made")
    let meetUndone = CRMSyncLog.withUndo([line("meetings", "create", "M5", 0, label: "Weekly sync"), line("meetings", "update", "M5", 1)],
                                         object: "meetings", hubspotId: "M5", error: nil, source: "click", now: t0.addingTimeInterval(2))
    expect(CallDelete.hubspotExtras(meetUndone).map(\.id) == ["M5"], "PB-6 T8: an undone rewrite does not hide the Meeting Pacenote made")

    // a note's label never holds its text: neither a new line nor a stored one
    let noteLine = CRMSyncEntry(object: "notes", action: "create", source: "click", hubspotId: "N2", label: "Mike said the budget is 40k")
    expect(noteLine.label.isEmpty, "PB-6 T8: a note line never keeps a label")
    let stored = Data("""
    [{"id":"x","at":"2026-12-04T10:00:00Z","object":"notes","action":"create","source":"click","hubspotId":"N3","fields":[],"old":{},
      "ok":true,"error":"","undone":false,"revision":"r","portal":"500","label":"Mike said the budget is 40k"}]
    """.utf8)
    let dec = JSONDecoder(); dec.dateDecodingStrategy = .iso8601
    let read = (try? dec.decode([CRMSyncEntry].self, from: stored)) ?? []
    expect(read.count == 1 && read[0].label.isEmpty && CallDelete.hubspotExtras(read).first?.name == "",
           "PB-6 T8: a note label on disk is never read back or listed")

    // the label survives the sync log on disk
    let dir = FileManager.default.temporaryDirectory.appendingPathComponent("pn-pb6-t8-\(UUID().uuidString)")
    try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
    defer { try? FileManager.default.removeItem(at: dir) }
    let logPath = dir.appendingPathComponent("call.crm-log.json").path
    expect(CRMSyncLog.save([line("tasks", "create", "T1", 0, label: "Send the deck to Emily")], path: logPath)
           && CRMSyncLog.read(path: logPath)?.first?.label == "Send the deck to Emily", "PB-6 T8: the label is saved and read back")
    let oldLine = Data("""
    [{"id":"y","at":"2026-12-04T10:00:00Z","object":"tasks","action":"create","source":"auto","hubspotId":"T5","fields":[],"old":{},
      "ok":true,"error":"","undone":false,"revision":"","portal":"500"}]
    """.utf8)
    expect(((try? dec.decode([CRMSyncEntry].self, from: oldLine)) ?? []).first?.label == "", "PB-6 T8: a line written before the label reads with none")

    // Apply's lines: a task by its subject, a contact by its name, a note never by its text
    var plan = CRMUpdatePlan.build(title: "Orbit", date: "", summary: ["Mike said the budget is 40k"], decisions: [], nextSteps: [],
                                   notionURL: "", transcript: nil, nextStep: "", closeDate: "", stage: nil, qualification: [:], mapping: [:],
                                   followUp: ("Send the deck to Emily", nil))
    plan.task = (subject: "Send the deck to Emily", due: nil)
    let applied = CRMSyncLog.applyEntries(plan: plan, done: [CRMUndoItem("notes", "N1"), CRMUndoItem("tasks", "T1"), CRMUndoItem("contacts", "P1")],
                                          error: nil, failed: nil, portal: "500", source: "click", sync: CRMSyncSettings(),
                                          labels: ["contacts/P1": "Emily Clark", "notes/N1": "Mike said the budget is 40k"])
    expect(applied.first { $0.object == "tasks" }?.label == "Send the deck to Emily", "PB-6 T8: Apply labels a task by its subject")
    expect(applied.first { $0.object == "contacts" }?.label == "Emily Clark", "PB-6 T8: Apply labels a contact by its name")
    expect(applied.first { $0.object == "notes" }?.label == "", "PB-6 T8: Apply never labels a note")

    // the people made by Auto and Apply carry the names of the contacts they created
    let people = CRMPeopleResult.labels(created: [("contacts", "P1"), ("companies", "CO1")],
                                        contacts: [CRMContact(id: "P1", name: "Emily Clark", email: "emily@example.com"),
                                                   CRMContact(id: "P9", name: "Mike Brown", email: "mike@example.com")])
    expect(people == ["contacts/P1": "Emily Clark"], "PB-6 T8: a created contact is labeled by its name, a found one is not: \(people)")

    // MARK: the groups of the sheet: reachability, the unreadable log, default keep
    let notionPages = CallDelete.notionExtras(Data(notionJSON.utf8))
    var f = DeleteFacts()
    f.recordExists = true; f.localFiles = 3
    f.notionURL = "https://www.notion.so/Weekly-sync-page"; f.notionKind = nil      // unconfirmed call page
    f.notionConnected = true; f.hubspotConnected = true; f.hubspotPortal = "500"
    f.notionExtras = notionPages; f.hubspotLog = log
    let groups = CallDelete.extras(f)
    func group(_ s: ExtraSystem, _ g: [DeleteExtrasGroup] = groups) -> DeleteExtrasGroup? { g.first { $0.system == s } }
    expect(groups.map(\.system) == [.notion, .hubspot], "PB-6 T8: one group per system that has items")
    expect(groups.allSatisfy { !$0.defaultOn }, "PB-6 T8: both systems' boxes are off by default (keep)")
    expect(CallDelete.defaults(CallDelete.options(f)).extras.isEmpty, "PB-6 T8: the sheet opens with no extras ticked")
    let empty = group(.notion)?.items.first { $0.name == "keep the old pricing" }
    expect(empty?.enabled == false && empty?.why == .extraNoID, "PB-6 T8: a Notion entry with an empty id is disabled")
    expect(group(.notion)?.items.filter(\.enabled).count == 2 && group(.notion)?.enabled == true, "PB-6 T8: the other Notion pages are enabled")
    let other = group(.hubspot)?.items.first { $0.id == "P2" }
    expect(other?.enabled == false && other?.why == .extraOtherPortal, "PB-6 T8: an item of another portal is listed disabled")
    expect(group(.hubspot)?.enabled == true, "PB-6 T8: HubSpot extras can be ticked when connected to their portal")

    // T9 fix round 1: the contacts fallback of spec 4.4 (contacts listed disabled, delete by hand in HubSpot)
    expect(!CallDelete.contactsByHand, "PB-6 T9: contacts are deleted with the revision check until a test portal shows updatedAt moves")
    let byHand = CallDelete.extras(f, contactsByHand: true)
    let handP1 = group(.hubspot, byHand)?.items.first { $0.id == "P1" }
    expect(handP1?.enabled == false && handP1?.why == .extraContactByHand, "PB-6 T9: with the fallback on, a contact is listed disabled (by hand)")
    let handOthers: [DeleteWhy?] = (group(.hubspot, byHand)?.items ?? []).filter { $0.type != "contacts" }.map(\.why)
    let plainOthers: [DeleteWhy?] = (group(.hubspot)?.items ?? []).filter { $0.type != "contacts" }.map(\.why)
    expect(!plainOthers.isEmpty && handOthers == plainOthers, "PB-6 T9: the fallback leaves tasks, notes and Meetings as they were")
    let handTick = CallDelete.toggleExtras(DeleteSelection(), .hubspot, on: true, groups: byHand)
    expect(!CallDelete.journalExtras(handTick, groups: byHand).contains { $0.type == "contacts" }, "PB-6 T9: a by-hand contact never reaches the journal")
    var onlyContacts = f; onlyContacts.notionExtras = []
    onlyContacts.hubspotLog = [line("contacts", "create", "P1", 12, label: "Emily Clark")]
    expect(group(.hubspot, CallDelete.extras(onlyContacts, contactsByHand: true))?.enabled == false
           && group(.hubspot, CallDelete.extras(onlyContacts, contactsByHand: false))?.enabled == true,
           "PB-6 T9: a HubSpot group of contacts only cannot be ticked with the fallback on")
    let offWhy: [DeleteWhy?] = (group(.hubspot, CallDelete.extras(f, contactsByHand: false))?.items ?? []).map(\.why)
    let defWhy: [DeleteWhy?] = (group(.hubspot)?.items ?? []).map(\.why)
    expect(!defWhy.isEmpty && offWhy == defWhy, "PB-6 T9: with the fallback off the groups are as before")

    var unread = f; unread.hubspotLog = nil
    let ug = group(.hubspot, CallDelete.extras(unread))
    expect(ug != nil && ug?.items.isEmpty == true && ug?.why == .extrasLogUnreadable && ug?.enabled == false,
           "PB-6 T8: an unreadable sync log gives a disabled HubSpot row, not an empty list")
    var nothing = f; nothing.hubspotLog = []; nothing.notionExtras = []
    expect(CallDelete.extras(nothing).isEmpty, "PB-6 T8: no items, no group")
    var offline = f; offline.notionConnected = false; offline.hubspotConnected = false
    let og = CallDelete.extras(offline)
    expect(group(.notion, og)?.why == .notionNotConnected && group(.hubspot, og)?.why == .hubspotNotConnected
           && og.allSatisfy { !$0.enabled }, "PB-6 T8: a system that is not connected is listed and cannot be ticked")
    var unknownPortal = f; unknownPortal.hubspotPortal = ""
    expect(group(.hubspot, CallDelete.extras(unknownPortal))?.enabled == false, "PB-6 T8: HubSpot extras need the connected portal")

    // MARK: ticks: independent of the parent place, an extras box alone enables Delete
    let opts = CallDelete.options(f)
    expect(opts.first { $0.place == .notion }?.enabled == false, "PB-6 T8: (fixture) the call page itself is unconfirmed")
    let none = DeleteSelection()
    let tickN = CallDelete.toggleExtras(none, .notion, on: true, groups: groups)
    expect(tickN.extras == [.notion] && tickN.chosen.isEmpty, "PB-6 T8: Notion extras tick with the call page unconfirmed")
    expect(CallDelete.canConfirm(tickN, options: opts, extras: groups), "PB-6 T8: an extras box alone enables Delete")
    expect(!CallDelete.canConfirm(none, options: opts, extras: groups), "PB-6 T8: nothing ticked, Delete is disabled")
    expect(CallDelete.plan(tickN, options: opts, extras: groups).extras == [.notion] && CallDelete.plan(tickN, options: opts, extras: groups).steps.isEmpty,
           "PB-6 T8: the plan has the extras and no place")
    let withLocal = CallDelete.toggle(tickN, .local, on: true, options: opts)
    expect(withLocal.extras == [.notion] && withLocal.chosen == [.local, .pacenote], "PB-6 T8: ticking a place keeps the extras")
    let offAgain = CallDelete.toggleExtras(withLocal, .notion, on: false, groups: groups)
    expect(offAgain.extras.isEmpty && offAgain.chosen == [.local, .pacenote], "PB-6 T8: unticking the extras keeps the places")
    var hubCall = f; hubCall.hubspotCallID = "C1"; hubCall.hubspotPortalOK = true
    let hubOpts = CallDelete.options(hubCall)
    let callOnly = CallDelete.toggle(DeleteSelection(), .hubspot, on: true, options: hubOpts)
    expect(callOnly.chosen == [.hubspot] && callOnly.extras.isEmpty && CallDelete.plan(callOnly, options: hubOpts, extras: groups).extras.isEmpty,
           "PB-6 T8: the Call can go while its extras stay")
    expect(CallDelete.toggleExtras(none, .hubspot, on: true, groups: CallDelete.extras(unread)).extras.isEmpty
           && CallDelete.toggleExtras(none, .notion, on: true, groups: og).extras.isEmpty,
           "PB-6 T8: an extras box that cannot be reached cannot be ticked")
    let both = CallDelete.toggleExtras(tickN, .hubspot, on: true, groups: groups)
    expect(CallDelete.plan(both, options: opts, extras: groups).extras == [.hubspot, .notion], "PB-6 T8: HubSpot extras before Notion's, like their places")
    expect(CallDelete.plan(DeleteSelection(extras: [.hubspot]), options: opts, extras: CallDelete.extras(unread)).isEmpty,
           "PB-6 T8: an unreachable extras system is never planned")

    // MARK: the journal copy: ticked systems only, enabled items only, ids and names, never in the ledger
    let copy = CallDelete.journalExtras(both, groups: groups)
    expect(Set(copy.map(\.id)) == ["page-decision-1", "page-risk-1", "M1", "T1", "N1", "P1"],
           "PB-6 T8: the journal gets every enabled item of the ticked systems: \(copy.map(\.id))")
    expect(CallDelete.journalExtras(tickN, groups: groups).allSatisfy { $0.system == .notion }, "PB-6 T8: an unticked system is not copied")
    var jids = DeleteIDs(); jids.extras = copy
    let enc = JSONEncoder(); enc.dateEncodingStrategy = .iso8601
    let back = (try? enc.encode(jids)).flatMap { try? dec.decode(DeleteIDs.self, from: $0) }
    expect(back?.extras == copy, "PB-6 T8: the extras survive the journal on disk")
    expect(back?.extras.first { $0.id == "P1" }.map { $0.portal == "500" && $0.revision == "r" && $0.type == "contacts" } == true,
           "PB-6 T8: the journal keeps each item's type, portal and revision")
    let oldIDs = Data(#"{"notionPageID":"abc","files":[]}"#.utf8)
    expect((try? dec.decode(DeleteIDs.self, from: oldIDs))?.extras == [], "PB-6 T8: a journal written before T8 reads with no extras")
    expect(DeletePlace.allCases.allSatisfy { p in !jids.remote(p).values.contains { $0.contains("Emily Clark") || $0.contains("ship the beta") } },
           "PB-6 T8: names never reach the ledger's ids")

    // one damaged extra in the journal drops only itself, not the whole list
    let mixed = Data(#"{"extras":[{"system":"fax","type":"tasks","id":"X1"},{"system":"hubspot","type":"tasks","id":"T1","name":"Book the demo"}]}"#.utf8)
    expect((try? dec.decode(DeleteIDs.self, from: mixed))?.extras.map(\.id) == ["T1"], "PB-6 T8: a damaged extra in the journal is left out alone")

    // MARK: the writers of the label in the app target (source): the automatic task add is run in hflow (CRMTaskFlowChecks)
    let app = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("LiveTips")
    func src(_ d: URL, _ n: String) -> String { (try? String(contentsOf: d.appendingPathComponent(n), encoding: .utf8)) ?? "" }
    let rec = src(app, "HubSpotSync.swift")
    expect(rec.contains("label: labels[$0.type + \"/\" + $0.id] ?? \"\""), "PB-6 T8: Auto's people lines carry the contact's name")
    let crmFlow = src(app, "CRMFlow.swift")
    expect(crmFlow.contains("labels: a.labels") && crmFlow.components(separatedBy: "labels: peopleLabels").count - 1 == 2,
           "PB-6 T8: Auto and Apply hand the contacts' names to the sync log")
}
