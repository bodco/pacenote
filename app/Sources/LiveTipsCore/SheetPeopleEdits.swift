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
}
