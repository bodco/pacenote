import Foundation

/// PB-314: the other side of a call as the PM left it. The invitees of the calendar event fill the list; a person the
/// PM added by hand stays, a person the PM took off stays off, even when the list is built again (the sheet is opened
/// again, the preparation runs, Start call shows the list). Pure, so CoreChecks can test it.
public struct HandPerson: Equatable {
    public var name: String
    public var company: String
    public init(name: String, company: String = "") { self.name = name; self.company = company }
}

public struct PeopleEdits: Equatable {
    public var added: [HandPerson] = []
    public var removed: [String] = []
    public init(added: [HandPerson] = [], removed: [String] = []) { self.added = added; self.removed = removed }
    public var isEmpty: Bool { added.isEmpty && removed.isEmpty }

    private static func same(_ a: String, _ b: String) -> Bool {
        a.caseInsensitiveCompare(b) == .orderedSame || PeopleSides.samePerson(a, b)
    }

    /// The list to show: the invitees without the ones taken off, then the ones added by hand. One person written two
    /// ways ("Emily C." invited, "Emily Carter" added) stays one chip.
    public static func apply(invited: [HandPerson], edits: PeopleEdits?) -> [HandPerson] {
        guard let e = edits, !e.isEmpty else { return invited }
        var out = invited.filter { p in !e.removed.contains { same($0, p.name) } }
        for a in e.added where !out.contains(where: { same($0.name, a.name) }) { out.append(a) }
        return out
    }

    /// The people of the call's own request (speaker names, "participants"): one list for both sides, so a person moved
    /// from one side to the other stays in it and a person taken off a side leaves it.
    public static func names(_ people: [String], theirs: PeopleEdits?, ours: PeopleEdits?) -> [String] {
        let both = PeopleEdits(added: (theirs?.added ?? []) + (ours?.added ?? []), removed: (theirs?.removed ?? []) + (ours?.removed ?? []))
        return apply(invited: people.map { HandPerson(name: $0) }, edits: both).map(\.name)
    }

    /// After a restart (fix round 1): the hand-added names read back from the call's saved sheet. Only additions: a
    /// name in the saved list that no participant of the call and no team member matches. A name the sheet lacks is
    /// never taken as removed, so an invitee added to the event later still fills the list.
    public static func seed(saved: [HandPerson], known: [String]) -> PeopleEdits {
        var added: [HandPerson] = []
        for p in saved where !p.name.isEmpty && !known.contains(where: { same($0, p.name) }) && !added.contains(where: { same($0.name, p.name) }) {
            added.append(p)
        }
        return PeopleEdits(added: added)
    }

    /// What the PM changed: `current` is the list on screen, `invited` what the invitees alone would give.
    public static func diff(current: [HandPerson], invited: [HandPerson]) -> PeopleEdits {
        PeopleEdits(added: current.filter { c in !invited.contains { same($0.name, c.name) } },
                    removed: invited.filter { i in !current.contains { same($0.name, i.name) } }.map(\.name))
    }

    /// Fix round 2: the restart read-back of a call's saved sheet (its `participants.theirs`): the team members of an
    /// older raw list are dropped, and only a name no participant, team member or own name of the PM matches is read
    /// back as added by hand. The PM's own names: an older sheet's raw invitee list was filtered by the first alias only.
    public static func seedFromSheet(saved: [HandPerson], participants: [String], team: [String], own: [String]) -> PeopleEdits {
        let people = saved.filter { PeopleSides.teamName(for: $0.name, team: team) == nil }
        return seed(saved: people, known: PeopleSides.merge(participants) + team + own)
    }
}

/// PB-314 fix round 2: both sides of a call from one place: the participants, the project's team, the audience, the
/// PM's own names and the PM's hand edits of either side. The sheet, the preparation's request and Start call all read
/// this, so they never disagree. With no edits it is the baseline the edits are measured against.
public struct CallSides: Equatable {
    public var ours: [String]
    public var theirs: [HandPerson]
    public init(ours: [String], theirs: [HandPerson]) { self.ours = ours; self.theirs = theirs }

    /// `internalCall`: everyone is on our side (audience "team"). `own`: the PM's names (config aliases), on neither
    /// list (the PM is "You"). `company`: the project's company for the invitees of the other side.
    public static func build(participants: [String], team: [String], internalCall: Bool, own: [String] = [], company: String = "",
                             theirEdits: PeopleEdits? = nil, ourEdits: PeopleEdits? = nil) -> CallSides {
        let isOwn: (String) -> Bool = { n in own.contains { !$0.isEmpty && $0.caseInsensitiveCompare(n) == .orderedSame } }
        let all: [String] = PeopleSides.merge(participants).filter { !$0.isEmpty && !isOwn($0) }
        var ours: [String] = []
        var theirs: [HandPerson] = []
        if internalCall {
            ours = all
        } else {
            for n in all {
                if let t = PeopleSides.teamName(for: n, team: team) {
                    if !ours.contains(t) { ours.append(t) }
                } else {
                    theirs.append(HandPerson(name: n, company: company))
                }
            }
        }
        let o: [String] = PeopleEdits.apply(invited: ours.map { HandPerson(name: $0) }, edits: ourEdits).map(\.name).filter { !isOwn($0) }
        let t: [HandPerson] = PeopleEdits.apply(invited: theirs, edits: theirEdits).filter { !isOwn($0.name) }
        return CallSides(ours: o, theirs: t)
    }

    /// The domain of a person written as an email ("mike@orbit.com" gives "orbit.com").
    public static func domain(_ name: String) -> String? {
        guard name.contains("@"), let d = name.split(separator: "@").last, !d.isEmpty else { return nil }
        return String(d)
    }

    /// The `participants` block of the sheet request: the PM first on our side, then the team; their side with
    /// company and domain when known.
    public func request(me: String) -> [String: [[String: String]]] {
        var o: [[String: String]] = me.isEmpty ? [] : [["name": me]]
        o += ours.filter { $0 != me }.map { n -> [String: String] in ["name": n] }
        let t: [[String: String]] = theirs.filter { $0.name != me }.map { p -> [String: String] in
            var d: [String: String] = ["name": p.name]
            if !p.company.isEmpty { d["company"] = p.company }
            if let dm = CallSides.domain(p.name) { d["domain"] = dm }
            return d
        }
        return ["ours": o, "theirs": t]
    }
}
