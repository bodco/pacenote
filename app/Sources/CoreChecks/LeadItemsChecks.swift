import Foundation
import LiveTipsCore

// PB-330: a team lead adds tasks and comments to a member's call. Parse, rights, retry with the same id, the stale rev,
// the switched-off right, and that nothing here touches the member's own text. Demo names only (Mike, Emily).

private func pb330JSON(_ o: [String: Any]) -> Data { (try? JSONSerialization.data(withJSONObject: o)) ?? Data() }
private func pb330Obj(_ d: Data?) -> [String: Any] { d.flatMap { (try? JSONSerialization.jsonObject(with: $0)) as? [String: Any] } ?? [:] }

private let pb330Call = "33333333-3333-3333-3333-333333333333"
private let pb330Org = "77777777-7777-7777-7777-777777777777"

private func pb330Answer(enabled: Bool = true, canAdd: Bool = true) -> Data {
    pb330JSON(["enabled": enabled, "can_add": canAdd, "items": [
        ["id": "li-1", "kind": "task", "task_id": NSNull(), "text": "Book the pilot kickoff", "assignee": "Mike", "due_date": "2026-12-30",
         "status": "open", "state": "active", "author": ["user_id": "u-emily", "name": "Emily"], "created_at": "2026-12-23T09:00:00Z",
         "rev": 2, "can_edit": true, "can_decline": false] as [String: Any],
        ["id": "li-2", "kind": "comment", "task_id": "t-1", "text": "Please add the date", "assignee": "", "due_date": NSNull(),
         "status": "open", "state": "declined", "author": ["user_id": "u-emily", "name": "Emily"], "created_at": "2026-12-23T09:05:00Z",
         "rev": 1, "can_edit": true, "can_decline": true] as [String: Any],
        ["id": "li-3", "kind": "comment", "task_id": "gone-task", "text": "Old comment", "status": "open", "state": "active",
         "author": ["user_id": "u-emily", "name": "Emily"], "rev": 1] as [String: Any],
        ["id": "li-4", "kind": "note", "text": "an unknown kind is skipped"]] as [[String: Any]]])
}

func leadItemsPB330() {
    // 1) parse: kinds, task_id only on a comment, states, rights, the unknown kind skipped
    guard let l = LeadItems.list(pb330Answer(), status: 200) else { expect(false, "PB-330: the list parses"); return }
    expect(l.items.map(\.id) == ["li-1", "li-2", "li-3"], "PB-330: an unknown kind is skipped (\(l.items.map(\.id)))")
    expect(l.enabled && l.canAdd && l.offersAdd, "PB-330: enabled and can_add")
    let t1 = l.items[0], c2 = l.items[1]
    expect(t1.isTask && t1.taskID == nil && t1.assignee == "Mike" && t1.dueDate == "2026-12-30" && t1.rev == 2 && t1.author.name == "Emily",
           "PB-330: a task's fields (\(t1))")
    expect(!c2.isTask && c2.taskID == "t-1" && c2.isDeclined && c2.dueDate == "", "PB-330: a comment on a task, declined, no date")
    expect(l.activeTasks.map(\.id) == ["li-1"] && l.declinedTasks.isEmpty && l.comments(on: "t-1").map(\.id) == ["li-2"],
           "PB-330: tasks and comments by task")
    expect(l.looseComments(known: ["t-1"]).map(\.id) == ["li-3"], "PB-330: a comment whose task is gone is kept apart, not dropped")
    expect(l.looseComments(known: ["t-1", "gone-task"]).isEmpty, "PB-330: a known task keeps its comments")

    // 2) an older server, a call not seen, off or no right: no buttons, no error
    for st in [404, 405, 403, 410, 500] { expect(LeadItems.list(Data("{}".utf8), status: st) == nil, "PB-330: status \(st) shows nothing") }
    expect(LeadItems.list(Data("not json".utf8), status: 200) == nil, "PB-330: a bad answer shows nothing")
    expect(LeadItems.list(pb330Answer(enabled: false), status: 200)?.offersAdd == false, "PB-330: enabled false: no Add task")
    expect(LeadItems.list(pb330Answer(canAdd: false), status: 200)?.offersAdd == false, "PB-330: can_add false: no Add task")
    expect(LeadItems.list(pb330JSON(["items": [Any]()]), status: 200)?.offersAdd == false, "PB-330: no flags read as off")

    // 3) paths: only a server id goes into the path; the organization as a query
    expect(LeadItems.path(call: pb330Call, org: pb330Org) == "/v1/calls/\(pb330Call)/lead-items?org_id=\(pb330Org)", "PB-330: the list path")
    expect(LeadItems.path(call: pb330Call) == "/v1/calls/\(pb330Call)/lead-items", "PB-330: no org, no query")
    expect(LeadItems.path(call: "../x") == nil && LeadItems.path(call: "") == nil && LeadItems.itemPath(call: pb330Call, item: "a/b") == nil,
           "PB-330: an id that could change the path is refused")
    expect(LeadItems.itemPath(call: pb330Call, item: "li-1") == "/v1/calls/\(pb330Call)/lead-items/li-1", "PB-330: the item path")

    // 4) a draft and its body: the id is the client's, the comment carries its task, a task its owner and date
    guard let d = LeadItems.draft(kind: "task", call: pb330Call, org: pb330Org, text: "  Send the deck  ", assignee: " Mike ",
                                  dueDate: "2026-12-31", id: "draft-1") else { expect(false, "PB-330: a task draft"); return }
    let b = pb330Obj(LeadItems.postBody(d))
    expect(b["id"] as? String == "draft-1" && b["kind"] as? String == "task" && b["text"] as? String == "Send the deck"
           && b["assignee"] as? String == "Mike" && b["due_date"] as? String == "2026-12-31" && b["task_id"] == nil, "PB-330: the task body (\(b))")
    expect(LeadItems.draft(kind: "task", call: pb330Call, org: "", text: "x", dueDate: "Friday", id: "d2")?.dueDate == "", "PB-330: only a day goes as due_date")
    expect(LeadItems.draft(kind: "task", call: pb330Call, org: "", text: "   ") == nil, "PB-330: empty text is no draft")
    expect(LeadItems.draft(kind: "comment", call: pb330Call, org: "", text: "ok") == nil, "PB-330: a comment needs a task")
    expect(LeadItems.draft(kind: "comment", call: pb330Call, org: "", text: "ok", taskID: "tasks/1") == nil, "PB-330: a bad task id is refused")
    let cd = LeadItems.draft(kind: "comment", call: pb330Call, org: "", text: "Looks good", taskID: "t-1", assignee: "Mike", dueDate: "2026-12-31", id: "c-9")
    let cb = pb330Obj(cd.map(LeadItems.postBody))
    expect(cb["task_id"] as? String == "t-1" && cb["assignee"] == nil && cb["due_date"] == nil, "PB-330: a comment has no owner or date (\(cb))")
    let fresh = LeadItems.draft(kind: "task", call: pb330Call, org: "", text: "a")?.id ?? ""
    expect(LeadItems.safeID(fresh) && fresh.count == 36, "PB-330: a fresh id is a UUID")

    // 5) retry: kept first, the same id never twice; sent, network, 5xx, off, refused
    var box = LeadItems.Outbox()
    var unsentDraft = d
    unsentDraft.by = "u-emily"
    box.keep(unsentDraft); box.keep(unsentDraft)
    expect(box.drafts.count == 1 && box.pending(call: pb330Call, me: "u-emily").map(\.id) == ["draft-1"], "PB-330: a retry keeps one entry")
    // two accounts on one Mac: the other one neither sees nor sends it, and it waits for its author
    expect(box.pending(call: pb330Call, me: "u-mike").isEmpty && box.pending(call: pb330Call, me: "").isEmpty, "PB-330: another account never gets a lead's unsent text")
    expect(LeadItems.Outbox.decode(box.encode()).pending(call: pb330Call, me: "u-emily").count == 1, "PB-330: the author still has it after a restart")
    expect(LeadItems.postBody(unsentDraft) == LeadItems.postBody(d), "PB-330: the account id stays on this Mac, never in the request")
    let again = LeadItems.Outbox.decode(box.encode())
    expect(again == box && LeadItems.postBody(again.drafts[0]) == LeadItems.postBody(d), "PB-330: the draft survives a quit with the same id and body")
    expect(LeadItems.Outbox.decode(nil) == LeadItems.Outbox() && LeadItems.Outbox.decode(Data("x".utf8)).drafts.isEmpty, "PB-330: no file, no drafts")
    let keys = Set(pb330Obj(box.encode()).keys)
    expect(keys == ["drafts"], "PB-330: the outbox keeps only the drafts")
    let saved = String(data: box.encode(), encoding: .utf8) ?? ""
    expect(saved.contains("Send the deck") && !saved.contains("summary") && !saved.contains("transcript"), "PB-330: only the lead's own text is kept")
    expect(LeadItems.sent(post: pb330JSON(["id": "draft-1", "kind": "task", "text": "Send the deck", "rev": 1] as [String: Any]), status: 201)
           == .done(LeadItems.Item(id: "draft-1", kind: "task", text: "Send the deck", rev: 1)), "PB-330: 201 is sent, with the item")
    // the server's own answers (lead_items.py): a retry is 200 with the item, a full call is 409 lead_items_full
    let full = pb330JSON(["type": "conflict", "title": "Conflict", "status": 409, "code": "lead_items_full",
                          "detail": "this call holds as many lead items as it may"] as [String: Any])
    expect(LeadItems.sent(post: full, status: 409) == .refused(409), "PB-330: a full call refuses, the lead's text is never dropped as sent")
    expect(LeadItems.sent(post: Data(), status: 409) == .refused(409), "PB-330: a 409 with no item is not sent")
    expect(LeadItems.sent(post: pb330JSON(["id": "draft-1", "kind": "task", "text": "Send the deck", "rev": 1] as [String: Any]), status: 200)
           == .done(LeadItems.Item(id: "draft-1", kind: "task", text: "Send the deck", rev: 1)), "PB-330: a retry of the same id is 200, sent")
    expect(LeadItems.draft(kind: "task", call: pb330Call, org: "", text: String(repeating: "a", count: 4000), id: "d4")?.text.count == 4000,
           "PB-330: 4000 characters go whole, as the server takes them")
    for st in [500, 502, 503, 429, 408] { expect(LeadItems.sent(post: Data(), status: st) == .later, "PB-330: \(st) waits and is sent again") }
    let off = pb330JSON(["type": "https://pacenote.bodco.pm/problems/lead_items_off", "title": "Forbidden", "status": 403] as [String: Any])
    expect(LeadItems.sent(post: off, status: 403) == .off, "PB-330: 403 lead_items_off is off")
    expect(LeadItems.sent(post: pb330JSON(["code": "lead_items_off"]), status: 403) == .off, "PB-330: the code form too")
    expect(LeadItems.sent(post: pb330JSON(["type": "forbidden"]), status: 403) == .refused(403), "PB-330: another 403 is refused, not off")
    expect(LeadItems.sent(post: Data(), status: 400) == .refused(400) && LeadItems.sent(post: Data(), status: 404) == .refused(404),
           "PB-330: 400 and 404 are refused")
    box.remove("draft-1")
    expect(box.drafts.isEmpty, "PB-330: a sent draft leaves the outbox")

    // 6) rights: the server's flags are the limit; nobody edits another person's comment text
    let lead = LeadItems.rights(t1, me: "u-emily")
    expect(lead.text && lead.fields && !lead.tick && !lead.decline, "PB-330: the lead edits their task's text, owner, date; no tick, no decline")
    let member = LeadItems.Item(id: "li-1", kind: "task", text: "Book the pilot kickoff", rev: 2, canEdit: true, canDecline: true)
    let mr = LeadItems.rights(member, me: "u-mike")
    expect(mr.text && mr.fields && mr.tick && mr.decline, "PB-330: the call's owner edits, ticks and declines a task")
    let memberOnComment = LeadItems.rights(c2, me: "u-mike")
    expect(!memberOnComment.text && memberOnComment.decline && !memberOnComment.tick, "PB-330: the member declines a comment, never edits its text")
    expect(LeadItems.rights(c2, me: "u-emily").text, "PB-330: the author edits their own comment while allowed")
    let locked = LeadItems.Item(id: "li-1", kind: "task", text: "x", rev: 3, canEdit: false, canDecline: false)
    expect(LeadItems.rights(locked, me: "u-emily") == LeadItems.Rights(), "PB-330: after the member edited or declined, the lead may change nothing")
    // the body never carries more than the rights
    expect(LeadItems.patchBody(locked, .init(text: "new", status: "done", state: "declined"), me: "u-emily") == nil, "PB-330: nothing allowed, nothing sent")
    let lb = pb330Obj(LeadItems.patchBody(t1, .init(text: "Book the kickoff", assignee: "Emily", dueDate: "2027-01-05", status: "done", state: "declined"), me: "u-emily"))
    expect(lb["rev"] as? Int == 2 && lb["text"] as? String == "Book the kickoff" && lb["assignee"] as? String == "Emily"
           && lb["due_date"] as? String == "2027-01-05" && lb["status"] == nil && lb["state"] == nil, "PB-330: the lead's PATCH (\(lb))")
    let mb = pb330Obj(LeadItems.patchBody(member, .init(status: "done"), me: "u-mike"))
    expect(mb["status"] as? String == "done" && mb["rev"] as? Int == 2 && mb.count == 2, "PB-330: the member ticks (\(mb))")
    let back = pb330Obj(LeadItems.patchBody(c2, .init(text: "edited by the member", state: "active"), me: "u-mike"))
    expect(back["state"] as? String == "active" && back["text"] == nil, "PB-330: a declined comment comes back; its text is not the member's to edit")
    expect(LeadItems.patchBody(member, .init(dueDate: "next week"), me: "u-mike") == nil, "PB-330: a due date that is no day is not sent")

    let noDay = pb330Obj(LeadItems.patchBody(t1, .init(dueDate: ""), me: "u-emily"))
    expect(noDay["due_date"] is NSNull && noDay.count == 2, "PB-330: a cleared date goes as null, never as an empty string (\(noDay))")

    // 7) a stale rev: 409 with the current item, without text; the local text stays, the rest is the server's
    let stale = pb330JSON(["item": ["id": "li-1", "kind": "task", "status": "done", "state": "active", "rev": 5, "can_edit": false, "can_decline": false] as [String: Any]])
    guard case .stale(let cur?) = LeadItems.sent(patch: stale, status: 409) else { expect(false, "PB-330: 409 is stale with the item"); return }
    let m = LeadItems.merged(stale: cur, local: t1)
    expect(m.rev == 5 && m.isDone && m.text == "Book the pilot kickoff" && !m.canEdit, "PB-330: the stale item keeps our text, takes rev and rights (\(m))")
    // the server's 409: the item under `current`, with no text, names or rights
    let real = pb330JSON(["type": "conflict", "status": 409, "code": "conflict",
                          "current": ["id": "li-1", "kind": "task", "status": "open", "state": "declined", "rev": 6, "due_date": NSNull()] as [String: Any]] as [String: Any])
    if case .stale(let now?) = LeadItems.sent(patch: real, status: 409) {
        let r = LeadItems.merged(stale: now, local: t1)
        expect(r.rev == 6 && r.isDeclined && r.text == t1.text && r.assignee == t1.assignee && r.author == t1.author && r.dueDate.isEmpty && !r.canEdit,
               "PB-330: `current` gives rev, state and date; the text, owner and author stay (\(r))")
    } else { expect(false, "PB-330: the server's 409 names the item `current`") }
    if case .stale(let top?) = LeadItems.sent(patch: pb330JSON(["id": "li-1", "kind": "task", "rev": 7] as [String: Any]), status: 409) {
        expect(top.rev == 7, "PB-330: the item at the top level too")
    } else { expect(false, "PB-330: a 409 with the item at the top level") }
    expect(LeadItems.sent(patch: off, status: 403) == .off && LeadItems.sent(patch: Data(), status: 503) == .later, "PB-330: PATCH off and later")

    // 8) task ids on the lead's page: aligned with TeamCallNotes.page's rows; a fallback id is no id
    guard let det = TeamCalls.detail(pb330JSON(["id": "c1", "tasks": [
        ["id": "t-1", "text": "Send the deck", "assignee": "Emily", "status": "open"],
        ["id": "t-2", "text": "Dropped one", "status": "dropped"],
        ["text": "No id here", "status": "open"],
        ["id": "t-4", "text": "send the deck", "status": "open"],
        ["id": "t-5", "text": "Book the room", "status": "done"]] as [[String: String]]] as [String: Any])) else { expect(false, "PB-330: the detail parses"); return }
    let page = TeamCallNotes.page(det, owner: "Mike")
    let ids = LeadItems.taskIDs(det)
    expect(ids.count == page.lists.tasks.count, "PB-330: one id per shown task (\(ids.count) vs \(page.lists.tasks.count))")
    expect(ids == ["t-1", nil, "t-5"], "PB-330: dropped and duplicate rows skipped as on the page, no fallback id (\(ids))")
    expect(LeadItems.taskIDs(TeamCalls.detail(pb330JSON(["id": "c2"]))!).isEmpty, "PB-330: notes-only tasks have no ids")

    // 9) the member's side: a register item finds its server task through the sync state
    var st = CallSync.State()
    st.items["tasks"] = ["send the deck": .init(id: "t-1", rev: 2, cid: "c-abc"), "other": .init(id: "t-9")]
    expect(LeadItems.serverTaskID(register: "c-abc", state: st) == "t-1", "PB-330: the register item's server task")
    expect(LeadItems.serverTaskID(register: "c-none", state: st) == nil && LeadItems.serverTaskID(register: "c-abc", state: nil) == nil,
           "PB-330: unknown item or no state: no task id")
    expect(LeadItems.serverTaskID(register: "c-old", text: "  Send   the DECK ", state: st) == "t-1",
           "PB-330: a state from before PB-325 (no register id) finds the task by its text key")
    expect(LeadItems.serverTaskID(register: "", text: "", state: st) == nil, "PB-330: no id and no text: nothing")

    // 10) the register: a lead's task on the member is a call task with its own mark; never on someone else, declined or done
    expect(LeadItems.onMember(t1, me: "Mike") && LeadItems.onMember(LeadItems.Item(id: "x", kind: "task", text: "a"), me: "Mike"),
           "PB-330: a task on the member (by name or unassigned)")
    expect(!LeadItems.onMember(LeadItems.Item(id: "x", kind: "task", text: "a", assignee: "Emily"), me: "Mike"), "PB-330: on someone else: not On you")
    expect(!LeadItems.onMember(c2, me: "Mike") && !LeadItems.onMember(LeadItems.Item(id: "x", kind: "task", text: "a", state: "declined"), me: "Mike")
           && !LeadItems.onMember(LeadItems.Item(id: "x", kind: "task", text: "a", status: "done"), me: "Mike"), "PB-330: comments, declined and done are not")
    let row = LeadItems.commitment(t1, call: "/Users/example/work/Orbit/live/2026-12-22 Orbit weekly.md", folder: "/Users/example/work/Orbit/live", project: "orbit")
    expect(row.id == "lead-li-1" && row.call == "2026-12-22 Orbit weekly.md" && row.mine && row.status == "open" && row.due == "2026-12-30",
           "PB-330: the register row (\(row))")
    expect(LeadItems.leadName(by: row.by) == "Emily" && LeadItems.leadName(by: "app") == nil, "PB-330: the row's mark names the lead")
    // a lead's row never meets the register's own ids ("c-" from makeID), so no fold or alias can take it for the member's
    let own = CommitmentRegister.makeID(call: row.call, owner: "me", text: row.text)
    expect(row.id.hasPrefix("lead-") && own.hasPrefix("c-") && row.id != own, "PB-330: the lead's row has its own id space")
    // had it been written into the register, an old call's picture tasks would vanish (legacy keeps them only while every
    // register item of the call is a page item): this is why the lead's row is only ever merged at display time
    let pic = [CallLists.Task(owner: "", text: "Send the notes", due: "")]
    expect(CommitmentRegister.legacy(pic, items: [row], call: row.call, them: "them").isEmpty,
           "PB-330: a lead's row in the register would hide the picture tasks (so it is never written there)")

    // 11) the organization's switch
    expect(LeadItems.policyOn(["lead_items": false]) == false && LeadItems.policyOn(["lead_items": true]) == true, "PB-330: the policy value")
    expect(LeadItems.policyOn(["allow_private_calls": true]) == nil, "PB-330: an older server has no switch")
    expect(pb330Obj(LeadItems.policyBody(on: false)) as? [String: Bool] == ["lead_items": false], "PB-330: the PATCH body")
    var owner = PacenoteServer.Org(id: pb330Org, name: "Northwind Studio", kind: "team", role: "owner", plan: "team")
    expect(LeadItems.ownsSwitch(owner), "PB-330: the owner sees the switch")
    owner.role = "admin"
    expect(!LeadItems.ownsSwitch(owner), "PB-330: an admin does not")
    owner.role = "owner"; owner.kind = "personal"
    expect(!LeadItems.ownsSwitch(owner), "PB-330: a personal space has no switch")

    // 12) the member's own text is never written: the app's lead file holds no write to the notes, transcript or register
    let dir = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
    let views = (try? String(contentsOf: dir.appendingPathComponent("LiveTips/LeadItemsViews.swift"), encoding: .utf8)) ?? ""
    let core = (try? String(contentsOf: dir.appendingPathComponent("LiveTipsCore/LeadItems.swift"), encoding: .utf8)) ?? ""
    expect(!views.isEmpty && !core.isEmpty, "PB-330: the lead files are there")
    for bad in ["CommitmentRegister.append", "CommitmentRegister.add", "CommitmentRegister.edit", "CommitmentRegister.mark", "register.add(",
                "register.mark(", "register.edit(", "CallPageEdit.save", ".write(toFile", "MeetingNotes.write"] {
        expect(!views.contains(bad) && !core.contains(bad), "PB-330: no \(bad) in the lead files")
    }
    expect(views.contains("lead-items-outbox.json") && views.components(separatedBy: ".write(to:").count == 2, "PB-330: the one file written is the outbox")

    // 13) the words, EN and UK together, no em dash
    let res = dir.deletingLastPathComponent().appendingPathComponent("Resources/i18n")
    func i18n(_ lang: String) -> [String: String] {
        ((try? JSONSerialization.jsonObject(with: (try? Data(contentsOf: res.appendingPathComponent("\(lang).json"))) ?? Data())) as? [String: String]) ?? [:]
    }
    let en = i18n("en"), uk = i18n("uk")
    let leadKeys = en.keys.filter { $0.hasPrefix("lead.") }.sorted()
    expect(leadKeys.count >= 30, "PB-330: the lead's words are there (\(leadKeys.count))")
    expect(leadKeys == uk.keys.filter { $0.hasPrefix("lead.") }.sorted(), "PB-330: the same lead keys in en and uk")
    for k in leadKeys {
        expect(!(uk[k] ?? "").isEmpty && !(en[k] ?? "").contains("\u{2014}") && !(uk[k] ?? "").contains("\u{2014}"), "PB-330: \(k) in uk, no em dash")
    }
    expect(en["lead.readonlyExceptTasks"] != en["team.readonly"], "PB-330: the label says what the lead can do")
}
