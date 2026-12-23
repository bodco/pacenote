import Foundation

/// Comments on a call, "Who can open it" and edits of its items (server contract of 23 December 2026). Shown only when the
/// organization in /v1/me has `call_sharing: true`; 404, 405 and 503 hide the controls without an error. Pure: the paths,
/// the bodies, the answers and the rules. Decoding is tolerant: a level, a reason or an anchor this build does not know
/// never breaks the page, and an unknown level is never written over.
public enum CallSharing {
    /// The server does not have it (yet): no controls and no error.
    public static func absent(_ status: Int) -> Bool { [404, 405, 501, 503].contains(status) }

    /// Every 409 says what it is. Only `conflict` is a stale revision; the others are refusals that a reload does not change.
    public enum Refusal: String { case conflict, commentsFull = "comments_full", itemsFull = "items_full", hasReplies = "has_replies" }
    /// nil: not a 409, or a code this build does not know (then the server's own words are shown).
    public static func refusal(_ status: Int, _ d: Data) -> Refusal? {
        guard status == 409 else { return nil }
        guard let c = obj(d)?["code"] as? String else { return .conflict }
        return Refusal(rawValue: c)
    }

    private static func obj(_ d: Data) -> [String: Any]? { (try? JSONSerialization.jsonObject(with: d)) as? [String: Any] }
    private static func json(_ o: [String: Any]) -> Data { (try? JSONSerialization.data(withJSONObject: o, options: [.sortedKeys])) ?? Data("{}".utf8) }
    private static func bool(_ v: Any?) -> Bool { (v as? Bool) == true }

    // MARK: access

    /// One nested level per person: who may comment may open, who may edit may do both.
    public enum Level: Int, CaseIterable, Comparable {
        case none, open, comment, edit
        public static func < (a: Level, b: Level) -> Bool { a.rawValue < b.rawValue }
        public var wire: String { ["none", "open", "comment", "edit"][rawValue] }
        public init?(wire: String) {
            guard let i = ["none", "open", "comment", "edit"].firstIndex(of: wire) else { return nil }
            self.init(rawValue: i)
        }
        /// The level after a click on the tick `box`: on gives it with everything under it, off takes it and everything above.
        public func ticking(_ box: Level, _ on: Bool) -> Level {
            guard box != .none else { return self }
            return on ? max(self, box) : min(self, Level(rawValue: box.rawValue - 1) ?? .none)
        }
        public func has(_ box: Level) -> Bool { box != .none && self >= box }
    }

    public struct Person: Identifiable, Equatable {
        public var id: String
        public var name: String
        public var level: Level
        public var reason: String
        public var locked: Bool
        /// A level this build does not know, sent back as it came.
        public var unknown: String?
        public init(id: String, name: String, level: Level, reason: String = "granted", locked: Bool = false, unknown: String? = nil) {
            self.id = id; self.name = name; self.level = level; self.reason = reason; self.locked = locked; self.unknown = unknown
        }
        /// What the person has without a grant: the author everything, a lead comments.
        public var least: Level { reason == "author" ? .edit : reason == "lead" ? .comment : .none }
        /// Which ticks can be clicked. The lead's row is locked, only Edit may be added to it.
        public func editable(_ box: Level) -> Bool {
            if unknown != nil || reason == "author" { return false }
            if reason == "lead" { return box == .edit }
            return !locked
        }
    }

    public struct Access: Equatable {
        public var rev: Int?
        public var canSet: Bool
        public var isPrivate: Bool
        /// The rest of the team.
        public var team: Level
        public var unknownTeam: String?
        public var people: [Person]
        /// Who can be added.
        public var candidates: [Person]
        public static let most = 50

        /// The grants a save sends: not the author, not a lead with only what a lead has.
        var grants: [(id: String, wire: String)] {
            people.compactMap { p in
                if let u = p.unknown { return (p.id, u) }
                return p.level > p.least ? (p.id, p.level.wire) : nil
            }
        }
        public var full: Bool { grants.count >= Self.most }
        /// Without `rev` nothing can be saved: another change could be written over.
        public var editable: Bool { canSet && !isPrivate && rev != nil }

        public mutating func tick(_ person: String, _ box: Level, _ on: Bool) {
            guard editable, let i = people.firstIndex(where: { $0.id == person }), people[i].editable(box) else { return }
            people[i].level = max(people[i].least, people[i].level.ticking(box, on))
        }
        public mutating func tickTeam(_ box: Level, _ on: Bool) {
            guard editable, unknownTeam == nil else { return }
            team = team.ticking(box, on)
        }
        /// A candidate gets the smallest level: to open the call.
        public mutating func add(_ person: String) {
            guard editable, !full, !people.contains(where: { $0.id == person }), var p = candidates.first(where: { $0.id == person }) else { return }
            p.level = .open; p.reason = "granted"; p.locked = false
            people.append(p)
            candidates.removeAll { $0.id == person }
        }
        /// A save would change something.
        public func differs(from o: Access) -> Bool {
            team != o.team || Dictionary(grants.map { ($0.id, $0.wire) }, uniquingKeysWith: { a, _ in a })
                != Dictionary(o.grants.map { ($0.id, $0.wire) }, uniquingKeysWith: { a, _ in a })
        }
    }

    public static func accessPath(org: String, call: String) -> String { "/v1/calls/" + call + "/access?" + TeamCalls.query([("org_id", org)]) }

    static func access(_ o: [String: Any]) -> Access? {
        guard let ps = o["people"] as? [[String: Any]] else { return nil }
        func person(_ x: [String: Any], _ reason: String) -> Person? {
            guard let id = x["user_id"] as? String, !id.isEmpty else { return nil }
            let w = (x["level"] as? String) ?? "none", l = Level(wire: w)
            return Person(id: id, name: (x["name"] as? String) ?? "", level: l ?? .none, reason: (x["reason"] as? String) ?? reason,
                          locked: bool(x["locked"]), unknown: l == nil ? w : nil)
        }
        let t = (o["team_level"] as? String) ?? "none"
        return Access(rev: o["rev"] as? Int, canSet: bool(o["can_set"]), isPrivate: bool(o["is_private"]), team: Level(wire: t) ?? .none,
                      unknownTeam: Level(wire: t) == nil ? t : nil, people: ps.compactMap { person($0, "granted") },
                      candidates: ((o["candidates"] as? [[String: Any]]) ?? []).compactMap { person($0, "granted") })
    }
    public static func access(_ d: Data) -> Access? { obj(d).flatMap(access) }
    /// 409: what is on the server now. The answer may carry it beside the problem's own fields.
    public static func accessConflict(_ d: Data) -> Access? { (obj(d)?["current"] as? [String: Any]).flatMap(access) }

    public static func accessBody(_ a: Access) -> Data {
        json(["rev": a.rev ?? 0, "team_level": a.unknownTeam ?? a.team.wire, "people": a.grants.map { ["user_id": $0.id, "level": $0.wire] }])
    }

    // MARK: the call

    /// What the answer of GET /v1/calls/{id} adds: my rights here and the revisions its items are edited by.
    public struct Info: Equatable {
        public var ownerID = ""
        public var ownerName = ""
        public var projectName = ""
        public var level: Level = .none
        public var canComment = false
        public var canEdit = false
        public var canSet = false
        public var comments = 0
        public var revs: [String: Int] = [:]
        /// The items the server gave an id to: only those can carry a comment.
        public var items = Set<String>()
        /// Something here is for me, also with a level this build does not know.
        public var shared: Bool { level != .none || canComment || canEdit || canSet }
        public init() {}
    }

    public static func info(_ d: Data) -> Info? {
        guard let o = obj(d) else { return nil }
        var i = Info()
        i.ownerID = (o["owner_id"] as? String) ?? ""; i.ownerName = (o["owner_name"] as? String) ?? ""
        i.projectName = (o["project_name"] as? String) ?? ""
        i.comments = (o["comment_count"] as? Int) ?? 0
        if let a = o["access"] as? [String: Any] {
            i.level = (a["level"] as? String).flatMap(Level.init(wire:)) ?? .none
            i.canComment = bool(a["can_comment"]); i.canEdit = bool(a["can_edit"]); i.canSet = bool(a["can_set"])
        }
        for k in ["decisions", "tasks", "risks"] {
            for x in (o[k] as? [[String: Any]]) ?? [] {
                guard let id = x["id"] as? String else { continue }
                i.items.insert(id)
                if let r = x["rev"] as? Int { i.revs[id] = r }
            }
        }
        return i
    }

    // MARK: the author's own page

    /// Where an own call is on the server.
    public struct Place: Equatable {
        public var org: String
        public var call: String
        public init(org: String, call: String) { self.org = org; self.call = call }
    }

    /// nil: the call is not on the server, is another account's, or its organization has no call_sharing. Then the page
    /// shows nothing of it and asks for nothing.
    public static func place(_ s: CallSync.State?, me: String, shares: (String) -> Bool) -> Place? {
        guard let s, !s.callID.isEmpty, !s.removed, !s.deletedElsewhere, !s.orgID.isEmpty, !CallOwner.norm(me).isEmpty,
              s.ownerID.isEmpty || CallOwner.same(s.ownerID, me), shares(s.orgID) else { return nil }
        return Place(org: s.orgID, call: s.callID)
    }

    /// The server's item of each row of the own page, found by the text as the sync finds it (CallSync.itemKey). Two rows
    /// with the same text take the items in their order, a dropped item goes last. nil: the server does not have the row.
    public static func matched(_ rows: [String], _ lines: [TeamCalls.Line], items: Set<String>) -> [String?] {
        func key(_ s: String) -> String { CallSync.itemKey(String(s.trimmingCharacters(in: .whitespacesAndNewlines).prefix(2000))) }
        let known = lines.filter { items.contains($0.id) }
        var free: [String: [String]] = [:]
        for l in known.filter({ $0.status != "dropped" }) + known.filter({ $0.status == "dropped" }) { free[key(l.text), default: []].append(l.id) }
        return rows.map { r in
            let k = key(r)
            guard let id = free[k]?.first else { return nil }
            free[k]?.removeFirst()
            return id
        }
    }

    // MARK: comments

    public enum Audience: String { case me, author, all }

    /// Whom a new comment can be shown to, the usual choice first: its author's call is open to everyone who can open it,
    /// anyone else writes to the author.
    public static func audiences(mine: Bool) -> [Audience] { mine ? [.all, .me] : [.author, .me] }

    public enum Anchor: Equatable {
        case call
        case moment(Int)
        /// "task", "decision" or "risk" and the item's id
        case item(String, String)
        case unknown

        static func read(_ v: Any?) -> Anchor {
            guard let o = v as? [String: Any], let k = o["kind"] as? String else { return .call }
            switch k {
            case "call": return .call
            case "moment": return (o["at_s"] as? Int).map { .moment(max(0, $0)) } ?? .unknown
            case "task", "decision", "risk": return (o["ref"] as? String).map { .item(k, $0) } ?? .unknown
            default: return .unknown
            }
        }
        var body: [String: Any]? {
            switch self {
            case .call: return ["kind": "call"]
            case .moment(let s): return ["kind": "moment", "at_s": s]
            case .item(let k, let r): return ["kind": k, "ref": r]
            case .unknown: return nil
            }
        }
    }

    public struct Comment: Identifiable, Equatable {
        public var id: String
        public var clientID = ""
        public var authorID = ""
        public var authorName = ""
        public var text = ""
        /// nil: an audience this build does not know
        public var audience: Audience?
        public var anchor: Anchor = .call
        public var parentID: String?
        public var created: Date?
        public var edited: Date?
        public var mine = false
        public init(id: String) { self.id = id }
    }

    public static let longest = 4000

    public static func commentsPath(org: String, call: String, comment: String? = nil) -> String {
        "/v1/calls/" + call + "/comments" + (comment.map { "/" + $0 } ?? "") + "?" + TeamCalls.query([("org_id", org)])
    }

    static func comment(_ o: [String: Any]) -> Comment? {
        guard let id = o["id"] as? String, !id.isEmpty else { return nil }
        var c = Comment(id: id)
        let a = o["author"] as? [String: Any]
        c.clientID = (o["client_id"] as? String) ?? ""
        c.authorID = (a?["id"] as? String) ?? ""; c.authorName = (a?["name"] as? String) ?? ""
        c.text = (o["text"] as? String) ?? ""
        c.audience = (o["visible_to"] as? String).flatMap(Audience.init(rawValue:))
        c.anchor = Anchor.read(o["anchor"]); c.parentID = o["parent_id"] as? String
        c.created = TeamCalls.date(o["created_at"]); c.edited = TeamCalls.date(o["edited_at"]); c.mine = bool(o["mine"])
        return c
    }
    public static func comment(_ d: Data) -> Comment? { obj(d).flatMap(comment) }
    public static func comments(_ d: Data) -> [Comment]? { (obj(d)?["items"] as? [[String: Any]])?.compactMap(comment) }

    /// A comment that is being written. `clientID` stays the same when a send is tried again, so it is never there twice.
    public struct Draft: Equatable {
        public var clientID: String
        public var text = ""
        public var audience: Audience
        public var anchor: Anchor
        public var parentID: String?
        public init(clientID: String = UUID().uuidString.lowercased(), audience: Audience, anchor: Anchor = .call, parentID: String? = nil) {
            self.clientID = clientID; self.audience = audience; self.anchor = anchor; self.parentID = parentID
        }
        /// An answer goes where its comment is, to the people who see it. nil when this build does not know who that is.
        public init?(reply to: Comment, clientID: String = UUID().uuidString.lowercased()) {
            guard let a = to.audience else { return nil }
            self.init(clientID: clientID, audience: a, anchor: to.anchor, parentID: to.id)
        }
        public var words: String { text.trimmingCharacters(in: .whitespacesAndNewlines) }
        public var ready: Bool { !words.isEmpty && words.unicodeScalars.count <= CallSharing.longest }

        public var body: Data {
            var o: [String: Any] = ["client_id": clientID, "text": words, "visible_to": audience.rawValue]
            if let p = parentID { o["parent_id"] = p } else if let a = anchor.body { o["anchor"] = a }
            return CallSharing.json(o)
        }
        /// A repeated send gives back the comment of the first one: what was changed in between, to be sent as an edit.
        public func change(from saved: Comment) -> Data? {
            var o: [String: Any] = [:]
            if saved.text != words { o["text"] = words }
            if parentID == nil, let a = saved.audience, a != audience { o["visible_to"] = audience.rawValue }
            return o.isEmpty ? nil : CallSharing.json(o)
        }
    }

    public static func editBody(text: String) -> Data { json(["text": text.trimmingCharacters(in: .whitespacesAndNewlines)]) }

    public struct Thread: Identifiable, Equatable {
        public var root: Comment
        public var replies: [Comment]
        public var id: String { root.id }
    }

    /// The comments with their answers, one level. An answer to an answer stands with the first comment; one whose comment
    /// is not here (deleted, or not shown to me) stands by itself, nothing is lost.
    public static func threads(_ all: [Comment]) -> [Thread] {
        let byID = Dictionary(all.map { ($0.id, $0) }, uniquingKeysWith: { a, _ in a })
        func root(_ c: Comment) -> String {
            var x = c, seen: Set<String> = [c.id]
            while let p = x.parentID, let up = byID[p], seen.insert(p).inserted { x = up }
            return x.id
        }
        var order: [String] = [], replies: [String: [Comment]] = [:]
        for c in all { let r = root(c); if r == c.id { order.append(r) } else { replies[r, default: []].append(c) } }
        return order.compactMap { id in byID[id].map { Thread(root: $0, replies: replies[id] ?? []) } }
    }

    /// The threads under each item of the page, and the rest: about the call, a moment of it, an item that is not on the
    /// page any more or an anchor this build does not know.
    public static func placed(_ t: [Thread], items: Set<String>) -> (at: [String: [Thread]], rest: [Thread]) {
        var at: [String: [Thread]] = [:], rest: [Thread] = []
        for x in t {
            if case .item(_, let ref) = x.root.anchor, items.contains(ref) { at[ref, default: []].append(x) } else { rest.append(x) }
        }
        return (at, rest)
    }

    /// Who may delete: the writer, and the author of the call. An edit is the writer's only.
    public static func canDelete(_ c: Comment, myCall: Bool) -> Bool { c.mine || myCall }

    // MARK: items, for an editor

    public static func itemPath(org: String, call: String, item: String? = nil) -> String {
        "/v1/calls/" + call + "/items" + (item.map { "/" + $0 } ?? "") + "?" + TeamCalls.query([("org_id", org)])
    }

    /// Only what was changed, with the revision it was changed from. nil: nothing to send.
    public static func itemBody(rev: Int, from old: TeamCalls.Line, to new: TeamCalls.Line, task: Bool) -> Data? {
        var o: [String: Any] = [:]
        let text = new.text.trimmingCharacters(in: .whitespacesAndNewlines)
        if text != old.text, !text.isEmpty { o["text"] = text }
        if task {
            if new.who != old.who { o["assignee"] = new.who }
            if new.due != old.due { o["due_date"] = new.due.isEmpty ? NSNull() : new.due as Any }
            if new.status != old.status { o["status"] = new.status }
        }
        guard !o.isEmpty else { return nil }
        o["rev"] = rev
        return json(o)
    }

    public static func newItemBody(clientID: String, kind: String, text: String) -> Data {
        json(["client_id": clientID, "kind": kind, "text": text.trimmingCharacters(in: .whitespacesAndNewlines)])
    }

    /// An item as PATCH and POST answer it, over what was sent: a field the answer leaves out stays as it was sent. Never for
    /// `current` of a 409: that has no text and no names, so the call is read again instead.
    public static func item(_ d: Data, over sent: TeamCalls.Line) -> (line: TeamCalls.Line, rev: Int?)? {
        guard let o = obj(d), let id = o["id"] as? String, !id.isEmpty else { return nil }
        let who = ["assignee", "made_by", "said_by"].lazy.compactMap { o[$0] as? String }.first ?? (o["assignee"] is NSNull ? "" : sent.who)
        return (TeamCalls.Line(id: id, text: (o["text"] as? String) ?? sent.text, who: who, status: (o["status"] as? String) ?? sent.status,
                               due: o["due_date"] is NSNull ? "" : (o["due_date"] as? String) ?? sent.due), o["rev"] as? Int)
    }
}
