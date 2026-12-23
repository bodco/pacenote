import Foundation

/// PB-329: what the lead's page of a colleague's call shows, read from the server's answer (TeamCalls.Detail). The
/// summary on the server is the call's whole <stem>.notes.md (CallSync.summaryBody), so it is read with the owner's own
/// parser (MeetingNotes.parse) and list rule (CallLists.resolve) into the blocks of the owner's call page. The other
/// sections of the notes, or the whole text when it has no "## Meeting notes", become plain blocks (headings, items,
/// paragraphs) with every Markdown mark taken off. Pure, for CoreChecks; the view only draws it.
public enum TeamCallNotes {
    /// One piece of the formatted text: a heading, a list item or a paragraph, with its time ("10:06:29", "" when none).
    public struct Block: Equatable {
        public enum Kind: Equatable { case heading, item, text }
        public var kind: Kind
        public var t: String
        public var text: String
        public init(_ kind: Kind, _ text: String, t: String = "") { self.kind = kind; self.text = text; self.t = t }
    }

    /// The people of the call by side: ours, theirs, and names the notes do not put on a side.
    public struct People: Equatable {
        public var ours: [String] = []
        public var theirs: [String] = []
        public var other: [String] = []
        public init(ours: [String] = [], theirs: [String] = [], other: [String] = []) { self.ours = ours; self.theirs = theirs; self.other = other }
        public var isEmpty: Bool { ours.isEmpty && theirs.isEmpty && other.isEmpty }
    }

    public struct Page: Equatable {
        /// The Meeting notes (nil: the notes have none, the page shows `rest` instead)
        public var notes: MeetingNotes.Notes?
        /// Decisions, tasks and risks: the server's rows when it has them, else the notes' (the owner's list rule)
        public var lists = CallLists.Lists()
        /// Per task of `lists.tasks`: done on the server
        public var taskDone: [Bool] = []
        /// The other sections of the notes as plain blocks; the whole text when there are no Meeting notes
        public var rest: [Block] = []
        public var people = People()
        /// The call's length in whole minutes, the one number the page shows
        public var minutes = 0
        public init() {}
    }

    /// Seconds to whole minutes, to the nearest one (the owner's page: max(1, rounded)); 0 stays 0.
    public static func minutes(_ s: Int) -> Int { s <= 0 ? 0 : max(1, Int((Double(s) / 60).rounded())) }

    /// "I", "me", "you" and their Ukrainian forms as an owner in the notes: the person whose call it is.
    static let firstPerson: Set<String> = ["i", "me", "you", "myself", "я", "мене", "мені", "ти", "ви", "тобі", "вам"]

    static func whose(_ who: String, owner: String) -> String {
        let w = who.trimmingCharacters(in: .whitespaces)
        return !owner.isEmpty && firstPerson.contains(w.lowercased()) ? owner : w
    }

    /// The page of a colleague's call. `owner`: the name of the person whose call it is ("" when unknown).
    public static func page(_ d: TeamCalls.Detail, owner: String = "") -> Page {
        var p = Page()
        let body = d.summary
        p.notes = MeetingNotes.parse(body).flatMap { $0.isEmpty && $0.threads.isEmpty && $0.recap.isEmpty ? nil : $0 }
        let mine = CallLists.resolve(situations: [], notes: body.isEmpty ? nil : body)
        var l = CallLists.Lists()
        if !d.decisions.isEmpty {
            l.decisionItems = CallLists.decisionItems(d.decisions.map { ["text": $0.text, "by": $0.who] as [String: Any] }); l.decisionsFrom = .pm
        } else { l.decisionItems = mine.decisionItems; l.decisionsFrom = mine.decisionsFrom }
        l.decisionItems = l.decisionItems.map { var i = $0; i.by = whose(i.by, owner: owner); return i }
        l.decisions = l.decisionItems.map(\.text)
        if !d.tasks.isEmpty {
            var seen = Set<String>()
            for x in d.tasks where x.status != "dropped" {      // a dropped task is gone from the owner's page too
                let text = CallLists.plain(x.text)
                guard !text.isEmpty, !MeetingNotes.isNothing(text), seen.insert(text.lowercased()).inserted else { continue }
                l.tasks.append(CallLists.Task(owner: whose(CallLists.plain(x.who), owner: owner), text: text, due: x.due))
                p.taskDone.append(x.status == "done")
            }
            l.tasksFrom = .pm
        } else {
            l.tasks = mine.tasks.map { var t = $0; t.owner = whose(t.owner, owner: owner); return t }
            l.tasksFrom = mine.tasksFrom
            p.taskDone = l.tasks.map { _ in false }
        }
        if !d.risks.isEmpty {
            l.riskItems = CallLists.cleanItems(d.risks.map { MeetingNotes.Item(text: $0.text) }); l.risksFrom = .pm
        } else { l.riskItems = mine.riskItems; l.risksFrom = mine.risksFrom }
        l.risks = l.riskItems.map(\.text)
        p.lists = l
        p.rest = blocks(body, skipMeetingNotes: p.notes != nil)
        let server = d.participants.filter { !$0.name.trimmingCharacters(in: .whitespaces).isEmpty }
        if server.isEmpty {
            p.people = people(body)
        } else {
            p.people = People(ours: server.filter { $0.internalSide }.map { $0.name }, theirs: server.filter { !$0.internalSide }.map { $0.name })
        }
        p.minutes = minutes(d.durationS)
        return p
    }

    /// The tabs of the page, in order. One Analysis tab: the call's numbers and, where the level allows, its analysis.
    public static func tabs(_ d: TeamCalls.Detail, _ p: Page, analysisAllowed: Bool) -> [String] {
        ["summary"] + (p.notes != nil && !p.rest.isEmpty ? ["discussed"] : []) + ["decisions", "tasks", "risks", "sheet"]
            + (d.sales == nil ? [] : ["sales"]) + (d.analysis != nil || analysisAllowed ? ["analysis"] : [])
    }

    // MARK: the notes header (livetips_m0.notes_check.header)

    static let peopleHeads = ["participants", "учасники"]
    static let oursWords = ["ours", "наші"], theirsWords = ["theirs", "їхні"]

    /// The participants line of the notes' header, "**Participants:** ours: Mike; theirs: Emily, David" (or names only).
    public static func people(_ notes: String) -> People {
        var out = People()
        for raw in notes.components(separatedBy: "\n") {
            let l = raw.trimmingCharacters(in: .whitespaces)
            if l.hasPrefix("## ") { break }
            guard let r = l.range(of: "^\\*\\*([^*]+):\\*\\*\\s*", options: .regularExpression) else { continue }
            let head = l[r].replacingOccurrences(of: "*", with: "").replacingOccurrences(of: ":", with: "").trimmingCharacters(in: .whitespaces).lowercased()
            guard peopleHeads.contains(head) else { continue }
            for part in l[r.upperBound...].components(separatedBy: ";") {
                var s = part.trimmingCharacters(in: .whitespaces)
                var side = 0
                for (k, words) in [(1, oursWords), (2, theirsWords)] {
                    if let w = words.first(where: { s.lowercased().hasPrefix($0 + ":") }) { side = k; s = String(s.dropFirst(w.count + 1)) }
                }
                let names = s.components(separatedBy: ",").map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
                switch side { case 1: out.ours += names; case 2: out.theirs += names; default: out.other += names }
            }
            break
        }
        return out
    }

    // MARK: formatted text

    static let timeRx = "^\\[([0-9]{1,2}:[0-9]{2}(:[0-9]{2})?)\\]\\s*"
    static let endTimeRx = "\\s*\\[([0-9]{1,2}:[0-9]{2}(:[0-9]{2})?)\\]\\s*$"

    /// A leading or closing "[10:06:29]" taken off as the time.
    static func timed(_ s: String) -> (String, String) {
        for rx in [timeRx, endTimeRx] {
            if let r = s.range(of: rx, options: .regularExpression) {
                let t = s[r].trimmingCharacters(in: CharacterSet(charactersIn: "[] "))
                var rest = s; rest.removeSubrange(r)
                return (t, rest.trimmingCharacters(in: .whitespaces))
            }
        }
        return ("", s)
    }

    /// The notes as plain blocks: no "#" heading marks, no list markers, no bracketed times (they go to `t`). Left out:
    /// the header (title, date and length, participants: the page header says them once), the "## Meeting notes"
    /// section when `skipMeetingNotes` (the page shows it as blocks), "### Evidence" (the code's JSON), the coverage line.
    public static func blocks(_ notes: String, skipMeetingNotes: Bool = false) -> [Block] {
        var out: [Block] = []
        var inMeeting = false, inEvidence = false, seenSection = false
        for raw in notes.components(separatedBy: "\n") {
            var l = raw.trimmingCharacters(in: .whitespaces)
            if l.isEmpty { continue }
            if l.hasPrefix("Coverage: ") { inMeeting = false; continue }
            if let r = l.range(of: "^#{1,6}\\s+", options: .regularExpression) {
                let level = l[r].filter { $0 == "#" }.count
                let title = String(l[r.upperBound...]).trimmingCharacters(in: .whitespaces)
                if level == 1 { continue }                               // "# Call notes: <title>": the page header has the title
                if level == 2 { seenSection = true; inMeeting = title.lowercased() == "meeting notes" && skipMeetingNotes; inEvidence = false }
                if level >= 3 { inEvidence = title.lowercased().hasPrefix("evidence") }
                if inMeeting || inEvidence { continue }
                let (t, text) = timed(CallLists.plain(title))
                if !text.isEmpty { out.append(Block(.heading, text, t: t)) }
                continue
            }
            if inMeeting || inEvidence { continue }
            if !seenSection, l.range(of: "^\\*\\*[^*]+:\\*\\*", options: .regularExpression) != nil { continue }   // the header lines
            if l.hasPrefix("{") && l.hasSuffix("}") { continue }        // a JSON line outside Evidence
            l = l.replacingOccurrences(of: "^(>\\s*)+", with: "", options: .regularExpression)
            var kind = Block.Kind.text
            if let r = l.range(of: "^([-*\u{2022}+]|[0-9]{1,2}[.)])\\s+", options: .regularExpression) {
                kind = .item; l = String(l[r.upperBound...])
                l = l.replacingOccurrences(of: "^\\[[ xX]\\]\\s+", with: "", options: .regularExpression)    // a check box
            }
            let (t, text) = timed(l.trimmingCharacters(in: .whitespaces))
            if !text.isEmpty { out.append(Block(kind, text, t: t)) }
        }
        while out.last?.kind == .heading { out.removeLast() }           // a heading with nothing under it
        return out
    }
}
