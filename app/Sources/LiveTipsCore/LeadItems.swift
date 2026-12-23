import Foundation

/// PB-330 (owner 23.12, option B): a team lead adds tasks and comments to a member's call; the member's own text stays
/// as it is. The contract (additive, server and app written against it in parallel):
/// GET /v1/calls/{call_id}/lead-items (the call's owner and its lead) -> {enabled, can_add, items: [...]}.
/// POST the same path {id, kind, task_id?, text, assignee?, due_date?} by the lead; the id is made here, so a retry adds
/// nothing twice. PATCH /v1/calls/{call_id}/lead-items/{id} {rev, text?, assignee?, due_date?, status?, state?}. A stale
/// rev answers 409 with the current item (without text). The right switched off: POST and the lead's PATCH answer 403
/// `lead_items_off`. Who may do what is the server's (`can_edit`, `can_decline`); this file never widens it.
/// Nothing here writes the member's notes, transcript or register: the lead's items live only on the server and in
/// LeadItemsStore's memory and cache.
public enum LeadItems {
    /// The problem `type` (or `code`) of a 403 when the organization switched the right off.
    public static let offCode = "lead_items_off"
    /// The organization policy key (GET and PATCH /v1/orgs/{id}/policy); on when the server does not send it.
    public static let policyKey = "lead_items"
    /// The longest text a lead may send: the server's own limit (lead_items.py TEXT_MAX), so nothing is cut before it.
    public static let maxText = 4000

    public struct Author: Equatable, Codable {
        public var userID: String
        public var name: String
        public init(userID: String = "", name: String = "") { self.userID = userID; self.name = name }
    }

    public struct Item: Equatable, Identifiable, Codable {
        public var id: String
        /// "task" or "comment"
        public var kind: String
        /// The commented task (a task of the call or a lead's task); nil for a task
        public var taskID: String?
        public var text: String
        public var assignee: String
        public var dueDate: String
        /// "open" or "done"
        public var status: String
        /// "active" or "declined"
        public var state: String
        public var author: Author
        public var createdAt: String
        public var rev: Int
        public var canEdit: Bool
        public var canDecline: Bool
        public init(id: String, kind: String, taskID: String? = nil, text: String, assignee: String = "", dueDate: String = "",
                    status: String = "open", state: String = "active", author: Author = Author(), createdAt: String = "",
                    rev: Int = 1, canEdit: Bool = false, canDecline: Bool = false) {
            self.id = id; self.kind = kind; self.taskID = taskID; self.text = text; self.assignee = assignee; self.dueDate = dueDate
            self.status = status; self.state = state; self.author = author; self.createdAt = createdAt; self.rev = rev
            self.canEdit = canEdit; self.canDecline = canDecline
        }
        public var isTask: Bool { kind == "task" }
        public var isDone: Bool { status == "done" }
        public var isDeclined: Bool { state == "declined" }
    }

    public struct List: Equatable {
        public var enabled: Bool
        public var canAdd: Bool
        public var items: [Item]
        public init(enabled: Bool = false, canAdd: Bool = false, items: [Item] = []) { self.enabled = enabled; self.canAdd = canAdd; self.items = items }
        /// Add task and Comment are offered only when the server says both (an older server, off, or no right: no buttons)
        public var offersAdd: Bool { enabled && canAdd }
        public var tasks: [Item] { items.filter(\.isTask) }
        public var activeTasks: [Item] { tasks.filter { !$0.isDeclined } }
        public var declinedTasks: [Item] { tasks.filter(\.isDeclined) }
        /// The comments on one task, oldest first, declined ones folded away by the view
        public func comments(on taskID: String) -> [Item] { items.filter { !$0.isTask && $0.taskID == taskID } }
        /// Comments whose task the page does not show (shown apart, never dropped)
        public func looseComments(known: Set<String>) -> [Item] {
            let ours = Set(tasks.map(\.id))
            return items.filter { !$0.isTask && !(known.contains($0.taskID ?? "") || ours.contains($0.taskID ?? "")) }
        }
        /// One item replaced by the server's answer (or added when new)
        public mutating func put(_ it: Item) {
            if let i = items.firstIndex(where: { $0.id == it.id }) { items[i] = it } else { items.append(it) }
        }
    }

    // MARK: paths and parse

    /// An id that can go into a request path: letters, digits and dashes (the same rule as a server call id).
    public static func safeID(_ s: String) -> Bool {
        !s.isEmpty && s.count <= 64 && s.allSatisfy { $0.isASCII && ($0.isLetter || $0.isNumber || $0 == "-") }
    }

    /// GET and POST. nil for an id that is not a server call id (nothing is asked then).
    public static func path(call: String, org: String = "") -> String? {
        guard safeID(call) else { return nil }
        return "/v1/calls/" + call + "/lead-items" + orgQuery(org)
    }

    public static func itemPath(call: String, item: String, org: String = "") -> String? {
        guard safeID(call), safeID(item) else { return nil }
        return "/v1/calls/" + call + "/lead-items/" + item + orgQuery(org)
    }

    static func orgQuery(_ org: String) -> String {
        org.range(of: "^[0-9A-Fa-f-]{36}$", options: .regularExpression) != nil ? "?org_id=" + org : ""
    }

    static func obj(_ d: Data) -> [String: Any]? { (try? JSONSerialization.jsonObject(with: d)) as? [String: Any] }

    public static func item(_ x: [String: Any]) -> Item? {
        guard let id = x["id"] as? String, !id.isEmpty, let kind = x["kind"] as? String, ["task", "comment"].contains(kind) else { return nil }
        let a = (x["author"] as? [String: Any]) ?? [:]
        let st = (x["status"] as? String) == "done" ? "done" : "open"
        let state = (x["state"] as? String) == "declined" ? "declined" : "active"
        let task = (x["task_id"] as? String).flatMap { $0.isEmpty ? nil : $0 }
        return Item(id: id, kind: kind, taskID: kind == "comment" ? task : nil, text: (x["text"] as? String) ?? "",
                    assignee: (x["assignee"] as? String) ?? "", dueDate: (x["due_date"] as? String) ?? "", status: st, state: state,
                    author: Author(userID: (a["user_id"] as? String) ?? "", name: (a["name"] as? String) ?? ""),
                    createdAt: (x["created_at"] as? String) ?? "", rev: (x["rev"] as? Int) ?? 0,
                    canEdit: (x["can_edit"] as? Bool) == true, canDecline: (x["can_decline"] as? Bool) == true)
    }

    /// The GET answer. Anything but a readable 200 is nil: an older server (404, 405), a call this person may not see
    /// (404, 403), a gone call (410), a failure. The page then shows no button and no error (criterion 5).
    public static func list(_ d: Data, status: Int) -> List? {
        guard status == 200, let o = obj(d) else { return nil }
        let items = ((o["items"] as? [[String: Any]]) ?? []).compactMap(item)
        return List(enabled: (o["enabled"] as? Bool) == true, canAdd: (o["can_add"] as? Bool) == true, items: items)
    }

    /// The 403 of a switched-off right (`type` or `code` of the problem, or its `detail` naming it).
    public static func isOff(_ d: Data, status: Int) -> Bool {
        guard status == 403 else { return false }
        guard let o = obj(d) else { return String(data: d, encoding: .utf8)?.contains(offCode) == true }
        for k in ["type", "code", "error"] where ((o[k] as? String) ?? "").hasSuffix(offCode) { return true }
        return ((o["detail"] as? String) ?? "").contains(offCode)
    }

    // MARK: a lead's draft (POST), kept until the server has it

    public struct Draft: Equatable, Codable, Identifiable {
        public var id: String
        public var call: String
        public var org: String
        public var kind: String
        public var taskID: String?
        public var text: String
        public var assignee: String
        public var dueDate: String
        /// The user id of the lead who wrote it. A Mac may have several accounts: another one never sees or sends it.
        public var by: String
        public init(id: String, call: String, org: String, kind: String, taskID: String?, text: String, assignee: String, dueDate: String,
                    by: String = "") {
            self.by = by
            self.id = id; self.call = call; self.org = org; self.kind = kind; self.taskID = taskID; self.text = text
            self.assignee = assignee; self.dueDate = dueDate
        }
    }

    /// A new task or comment of the lead. nil for empty text, a comment without a real task id, or a bad call id.
    /// `id`: a fresh lower-case UUID by default; the same draft is sent again with the same id after a failure.
    public static func draft(kind: String, call: String, org: String, text: String, taskID: String? = nil, assignee: String = "",
                             dueDate: String = "", id: String = UUID().uuidString.lowercased()) -> Draft? {
        let t = String(text.trimmingCharacters(in: .whitespacesAndNewlines).prefix(maxText))
        guard !t.isEmpty, safeID(call), safeID(id), ["task", "comment"].contains(kind) else { return nil }
        if kind == "comment" { guard let tid = taskID, safeID(tid) else { return nil } }
        let due = dueDate.trimmingCharacters(in: .whitespaces)
        return Draft(id: id, call: call, org: org, kind: kind, taskID: kind == "comment" ? taskID : nil, text: t,
                     assignee: kind == "task" ? String(assignee.trimmingCharacters(in: .whitespaces).prefix(200)) : "",
                     dueDate: kind == "task" && isDay(due) ? due : "")
    }

    /// yyyy-MM-dd
    public static func isDay(_ s: String) -> Bool { s.range(of: "^\\d{4}-\\d{2}-\\d{2}$", options: .regularExpression) != nil }

    public static func postBody(_ d: Draft) -> Data {
        var o: [String: Any] = ["id": d.id, "kind": d.kind, "text": d.text]
        if d.kind == "comment", let t = d.taskID { o["task_id"] = t }
        if !d.assignee.isEmpty { o["assignee"] = d.assignee }
        if !d.dueDate.isEmpty { o["due_date"] = d.dueDate }
        return (try? JSONSerialization.data(withJSONObject: o, options: [.sortedKeys])) ?? Data()
    }

    /// What a sent POST or PATCH came to.
    public enum Sent: Equatable {
        /// The server has it (the answer's item when it sent one). A POST of an id it already has counts as sent.
        case done(Item?)
        /// Not reached, or the server failed (network, 5xx, 429): kept, sent again later with the same id
        case later
        /// The organization switched the right off (403 lead_items_off): the text stays in the field, not sent again
        case off
        /// A stale rev (409 on PATCH): the server's current item, without text
        case stale(Item?)
        /// Refused for another reason (400, 403, 404): not sent again; the text stays in the field
        case refused(Int)
    }

    public static func sent(post d: Data, status: Int) -> Sent {
        switch status {
        case 200, 201: return .done(obj(d).flatMap(item))
        // A retry of a sent draft answers 200 with the item. A 409 is the call's limit (`lead_items_full`): the server
        // has nothing, so the text must stay; only an answer that carries the item itself counts as sent.
        case 409:
            if let it = obj(d).flatMap(item) { return .done(it) }
            return .refused(status)
        case 403 where isOff(d, status: status): return .off
        case 408, 429, 500...599: return .later
        default: return .refused(status)
        }
    }

    public static func sent(patch d: Data, status: Int) -> Sent {
        switch status {
        case 200, 201: return .done(obj(d).flatMap(item))
        case 409:
            let o = obj(d)
            // the server names it `current` (id, kind, status, state, rev, due_date: never text, names or rights)
            let cur = (o?["current"] as? [String: Any]) ?? (o?["item"] as? [String: Any])
            return .stale(cur.flatMap(item) ?? o.flatMap(item))
        case 403 where isOff(d, status: status): return .off
        case 408, 429, 500...599: return .later
        default: return .refused(status)
        }
    }

    /// The pending drafts of this Mac (the lead's own text, the item id and the call id only, never anything of the
    /// member's call, D47.9). Kept in Application Support so a quit does not lose them.
    public struct Outbox: Equatable, Codable {
        public var drafts: [Draft] = []
        public init(drafts: [Draft] = []) { self.drafts = drafts }
        /// The same id replaces (a retry never makes a second entry)
        public mutating func keep(_ d: Draft) {
            if let i = drafts.firstIndex(where: { $0.id == d.id }) { drafts[i] = d } else { drafts.append(d) }
        }
        public mutating func remove(_ id: String) { drafts.removeAll { $0.id == id } }
        /// The signed-in lead's own waiting drafts of a call; nobody signed in, none
        public func pending(call: String, me: String) -> [Draft] { drafts.filter { $0.call == call && !me.isEmpty && $0.by == me } }
        public static func decode(_ d: Data?) -> Outbox { d.flatMap { try? JSONDecoder().decode(Outbox.self, from: $0) } ?? Outbox() }
        public func encode() -> Data { (try? JSONEncoder().encode(self)) ?? Data() }
    }

    // MARK: changes (PATCH)

    public struct Change: Equatable {
        public var text: String?
        public var assignee: String?
        public var dueDate: String?
        public var status: String?
        public var state: String?
        public init(text: String? = nil, assignee: String? = nil, dueDate: String? = nil, status: String? = nil, state: String? = nil) {
            self.text = text; self.assignee = assignee; self.dueDate = dueDate; self.status = status; self.state = state
        }
        public var isEmpty: Bool { text == nil && assignee == nil && dueDate == nil && status == nil && state == nil }
    }

    /// What this person may change on an item. The server's flags are the limit: `canEdit` for the fields, `canDecline`
    /// for the tick and Decline (the call's owner). Nobody edits another person's comment text; a task's text only with
    /// `canEdit`. `me`: the signed-in user id.
    public struct Rights: Equatable {
        public var text = false
        public var fields = false        // assignee and due date (tasks)
        public var tick = false          // open and done (tasks, the call's owner)
        public var decline = false       // declined and back to active (the call's owner)
        public init(text: Bool = false, fields: Bool = false, tick: Bool = false, decline: Bool = false) {
            self.text = text; self.fields = fields; self.tick = tick; self.decline = decline
        }
    }

    public static func rights(_ it: Item, me: String) -> Rights {
        var r = Rights()
        let ownComment = !it.isTask && !me.isEmpty && it.author.userID.lowercased() == me.lowercased()
        r.text = it.canEdit && (it.isTask || ownComment)
        r.fields = it.canEdit && it.isTask
        r.tick = it.canDecline && it.isTask
        r.decline = it.canDecline
        return r
    }

    /// The PATCH body: the item's rev and only what this person may change (anything else is left out, so a view can
    /// never send more than the rights allow).
    public static func patchBody(_ it: Item, _ c: Change, me: String) -> Data? {
        let r = rights(it, me: me)
        var o: [String: Any] = ["rev": it.rev]
        if let v = c.text, r.text {
            let t = String(v.trimmingCharacters(in: .whitespacesAndNewlines).prefix(maxText))
            if !t.isEmpty, t != it.text { o["text"] = t }
        }
        if let v = c.assignee, r.fields, v != it.assignee { o["assignee"] = String(v.trimmingCharacters(in: .whitespaces).prefix(200)) }
        if let v = c.dueDate, r.fields, v != it.dueDate, v.isEmpty || isDay(v) {
            o["due_date"] = v.isEmpty ? NSNull() : v as Any        // no day is null: the server refuses an empty string
        }
        if let v = c.status, r.tick, ["open", "done"].contains(v), v != it.status { o["status"] = v }
        if let v = c.state, r.decline, ["active", "declined"].contains(v), v != it.state { o["state"] = v }
        guard o.count > 1 else { return nil }
        return try? JSONSerialization.data(withJSONObject: o, options: [.sortedKeys])
    }

    /// A 409's current item has no text, owner or author: those shown stay the ones we had; rev, status, state, date and
    /// rights are the server's (no rights in it means none until the list is read again, which the store does at once).
    public static func merged(stale server: Item, local: Item) -> Item {
        var x = server
        if x.text.isEmpty { x.text = local.text }
        if x.assignee.isEmpty { x.assignee = local.assignee }
        if x.author == Author() { x.author = local.author }
        if x.createdAt.isEmpty { x.createdAt = local.createdAt }
        if x.taskID == nil { x.taskID = local.taskID }
        return x
    }

    // MARK: which task a comment is on

    /// The lead's page: the server id of each task the page shows (TeamCallNotes.page's rows, in the same order and
    /// with the same skips). nil where the row has no real server id (the notes' own tasks, a fallback "tasks-N"):
    /// such a row gets no Comment button.
    public static func taskIDs(_ d: TeamCalls.Detail) -> [String?] {
        guard !d.tasks.isEmpty else { return [] }
        var seen = Set<String>(), out: [String?] = []
        for (i, x) in d.tasks.enumerated() where x.status != "dropped" {
            let text = CallLists.plain(x.text)
            guard !text.isEmpty, !MeetingNotes.isNothing(text), seen.insert(text.lowercased()).inserted else { continue }
            out.append(x.id == "tasks-\(i)" || !safeID(x.id) ? nil : x.id)
        }
        return out
    }

    /// The member's page: the server id of a register item of this call. The sync state's tasks keep the register id
    /// (PB-325); a state from before that has none, so the task's text key finds it (CallSync.itemKey).
    public static func serverTaskID(register cid: String, text: String = "", state: CallSync.State?) -> String? {
        guard let tasks = state?.items["tasks"] else { return nil }
        if !cid.isEmpty, let id = tasks.values.filter({ $0.cid == cid }).map(\.id).sorted().first { return id }
        let key = CallSync.itemKey(text)
        return key.isEmpty ? nil : tasks[key]?.id
    }

    // MARK: the member's task register

    /// A lead's task in the member's register (Tracker > On you): open, active and on the member (no assignee, or the
    /// member's own name). `me`: the member's name in Pacenote.
    public static func onMember(_ it: Item, me: String) -> Bool {
        guard it.isTask, !it.isDeclined, !it.isDone else { return false }
        let a = it.assignee.trimmingCharacters(in: .whitespaces).lowercased()
        return a.isEmpty || a == "me" || (!me.isEmpty && a == me.trimmingCharacters(in: .whitespaces).lowercased())
    }

    /// The register row of a lead's task: the call's row shape, `by` "lead" and the author's name, id "lead-<id>" so it
    /// never meets an id of the commitments file. Never written to that file.
    public static func commitment(_ it: Item, call: String, folder: String, project: String) -> Commitment {
        var c = Commitment(id: "lead-" + it.id, text: it.text, owner: "me", project: project, series: "", call: (call as NSString).lastPathComponent,
                           t: "", created: it.createdAt, due: it.dueDate, by: "lead:" + it.author.name)
        c.status = it.isDone ? "done" : "open"
        c.folder = folder
        return c
    }

    /// `by` of a register row that is a lead's task, and its author's name.
    public static func leadName(by: String) -> String? { by.hasPrefix("lead:") ? String(by.dropFirst(5)) : nil }

    // MARK: the organization's switch

    /// The policy answer's switch (the server's default is on). nil when the answer has no such key: an older server,
    /// so the Settings row is not shown.
    public static func policyOn(_ o: [String: Any]) -> Bool? { o[policyKey] as? Bool }

    public static func policyBody(on: Bool) -> Data {
        (try? JSONSerialization.data(withJSONObject: [policyKey: on])) ?? Data()
    }

    /// Who sees the switch: the organization's owner of a team organization.
    public static func ownsSwitch(_ o: PacenoteServer.Org) -> Bool { o.kind == "team" && o.role == "owner" }
}
