import Foundation
import LiveTipsCore

/// Calls > Team (style Daybook): the dates of a day, a week and a month, calls and shared events as one list, several people.
func teamBoardChecks() {
    typealias B = TeamBoard
    var cal = Calendar(identifier: .gregorian)
    cal.timeZone = TimeZone(identifier: "Europe/Kyiv")!
    var us = Calendar(identifier: .gregorian)
    us.timeZone = TimeZone(identifier: "America/New_York")!; us.firstWeekday = 1
    func at(_ y: Int, _ m: Int, _ d: Int, _ h: Int = 0, _ mi: Int = 0, _ c: Calendar? = nil) -> Date {
        (c ?? cal).date(from: DateComponents(year: y, month: m, day: d, hour: h, minute: mi))!
    }
    func entry(_ id: String, _ who: String, _ s: Date, name: String = "") -> B.Entry {
        B.Entry(id: id, callID: id, orgID: "o", ownerID: who, ownerName: name, title: "Call " + id, start: s, end: s.addingTimeInterval(1800))
    }

    // dates
    let w = B.range(.week, at(2026, 12, 31, 15), calendar: cal)
    expect(w.start == at(2026, 12, 28) && w.end == at(2027, 1, 4), "Team: the week over New Year is Monday to Monday")
    expect(B.range(.week, at(2027, 1, 3, 12, 0, us), calendar: us).start == at(2026, 12, 28, 0, 0, us), "Team: a Sunday is the end of its week where weeks start on Sunday too")
    expect(B.range(.month, at(2026, 12, 31, 23), calendar: cal) == DateInterval(start: at(2026, 12, 1), end: at(2027, 1, 1)), "Team: December ends in the next year")
    let oct = B.range(.week, at(2026, 10, 25, 12), calendar: cal)
    expect(oct.duration == 7 * 86400 + 3600 && oct.end == at(2026, 10, 26), "Team: the week the clock goes back is an hour longer")
    expect(B.move(.month, at(2027, 1, 31, 9), by: 1, calendar: cal) == at(2027, 2, 1), "Team: the month after 31 January is February")
    expect(B.move(.month, at(2027, 1, 15), by: -1, calendar: cal) == at(2026, 12, 1), "Team: the month before January is December")
    expect(B.move(.week, at(2026, 10, 21, 9), by: 1, calendar: cal) == at(2026, 10, 28), "Team: a week over the clock change is the same weekday")
    expect(B.move(.day, at(2026, 12, 31, 18), by: 1, calendar: cal) == at(2027, 1, 1), "Team: the day after 31 December")

    // columns and rows
    let sat = entry("s", "a", at(2027, 1, 2, 10))
    expect(B.weekDays(at(2026, 12, 30), [], calendar: cal).map { cal.component(.day, from: $0) } == [28, 29, 30, 31, 1], "Team: five columns over the year boundary")
    expect(B.weekDays(at(2026, 12, 30), [sat], calendar: cal).map { cal.component(.day, from: $0) } == [28, 29, 30, 31, 1, 2], "Team: a Saturday with a call is a column, the Sunday is not")
    let aug = B.monthRows(at(2026, 8, 20), [], calendar: cal)          // 1 August 2026 is a Saturday
    expect(aug.count == 5 && aug.allSatisfy { $0.count == 5 } && aug[0][0].map { cal.component(.day, from: $0) } == 3, "Team: a row with only a weekend is left out")
    let aug2 = B.monthRows(at(2026, 8, 20), [entry("x", "a", at(2026, 8, 1, 10))], calendar: cal)
    expect(aug2.count == 6 && aug2[0].count == 6 && aug2[0][5].map { cal.component(.day, from: $0) } == 1, "Team: the weekend shows when a call is on it")
    expect(B.monthRows(at(2027, 1, 9), [entry("d", "a", at(2026, 12, 27, 10))], calendar: cal)[0].count == 5, "Team: a weekend call of another month adds no column")
    expect(B.monthRows(at(2027, 1, 9), [], calendar: cal)[0].map { $0 == nil } == [true, true, true, true, false], "Team: days of another month are empty")

    // the same moment is another day in another time zone
    let late = entry("l", "a", at(2026, 12, 31, 23, 30, us))
    expect(B.on(at(2026, 12, 31, 0, 0, us), [late], calendar: us).count == 1 && B.on(at(2027, 1, 1), [late], calendar: cal).count == 1,
           "Team: a call is on the day of the viewer's time zone")

    // calls and shared events
    func item(_ id: String, _ who: String, _ s: Date, _ title: String?, priv: Bool = false) -> TeamCalls.Item {
        let iso = ISO8601DateFormatter()
        var o: [String: Any] = ["id": id, "owner_id": who, "owner_name": who.uppercased(), "started_at": iso.string(from: s), "duration_s": 1800, "is_private": priv, "comment_count": 2]
        if let title { o["title"] = title }
        return TeamCalls.page(try! JSONSerialization.data(withJSONObject: ["items": [o]]))!.items[0]
    }
    func event(_ who: String, _ s: Date, _ title: String) -> TeamCalendar.Shared {
        .init(orgID: "o", ownerID: who, ownerName: who.uppercased(), title: title, start: s, end: s.addingTimeInterval(3600), attendees: 3, link: nil)
    }
    let ten = at(2026, 12, 23, 10)
    let m = B.merge(org: "o", calls: [item("c1", "a", ten.addingTimeInterval(120), "Orbit weekly"), item("c2", "me", ten, "Mine"), item("c3", "b", ten.addingTimeInterval(60), nil, priv: true)],
                    granted: [item("c1", "a", ten, "Orbit weekly"), item("c9", "z", ten.addingTimeInterval(7200), "Opened to me")],
                    events: [event("a", ten, "Orbit weekly"), event("b", ten, "Salary talk"), event("d", ten, "Orbit weekly"), event("ME", ten, "Mine")], me: "me")
    expect(m.compactMap(\.callID).sorted() == ["c1", "c3", "c9"], "Team: my own calls are left out and a call is there once")
    expect(m.filter { $0.callID == nil }.map(\.ownerID) == ["d"], "Team: an event is left out only when that person's call was recorded from it")
    expect(m.first { $0.callID == "c3" }?.title == "", "Team: a private call never takes the name of the event")
    expect(m.first { $0.callID == "c9" }?.granted == true && m.first { $0.callID == "c1" }?.granted == false && m.first { $0.callID == "c1" }?.comments == 2,
           "Team: a call opened by name is marked, one of the team is not")

    // people
    let list = ["Mike Ross", "Emily Clark", "Emily Hall", "me"].map { n in "{\"user_id\":\"\(n == "me" ? "me" : n)\",\"name\":\"\(n)\"}" }.joined(separator: ",")
    let people = TeamCalls.people(Data("{\"people\":[\(list)]}".utf8))!.people
    let ps = B.people(people, [entry("q", "gone", ten, name: "Ann Lee"), entry("r", "Mike Ross", ten)], me: "ME")
    expect(ps.map(\.name) == ["Ann Lee", "Emily Clark", "Emily Hall", "Mike Ross"], "Team: the list, whoever else has a call, and not me")
    let short = B.shortNames(ps)
    expect(short["Mike Ross"] == "Mike" && short["Emily Clark"] == "Emily C." && short["Emily Hall"] == "Emily H.", "Team: two Emilys get a letter")
    expect(B.shortNames([.init(id: "1", name: "Emily Clark"), .init(id: "2", name: "Emily Cole"), .init(id: "3", name: "sam@example.com")])
           == ["1": "Emily Clark", "2": "Emily Cole", "3": "sam"], "Team: the same letter too gives the whole name, an address ends at @")
    expect(B.shortNames([.init(id: "1", name: "Emily"), .init(id: "2", name: "Emily")]).count == 2, "Team: two equal names do not break the list")
    let es = [entry("1", "a", ten), entry("2", "b", ten), entry("3", "c", ten), entry("4", "b", ten)]
    var pick = B.toggled(B.toggled([], "a"), "b")
    expect(B.filter(es, pick).map(\.id) == ["1", "2", "4"] && B.filter(es, []).count == 4, "Team: two people, and nobody chosen is everyone")
    pick = B.toggled(pick, "a")
    expect(pick == ["b"] && B.picked(["left"], among: ps).isEmpty, "Team: a second click takes a person off; someone who left does not empty the screen")
    expect(B.tally(es).map(\.n) == [2, 1, 1] && B.tally(es)[0].person.id == "b", "Team: the busiest first")

    // requests
    var f = TeamCalls.Filter(from: ten, to: ten.addingTimeInterval(60)); f.owners = ["b", "a"]
    let p = TeamCalls.listPath(org: "o", filter: f)
    expect(p.contains("scope=team") && p.contains("owners=a&owners=b") && TeamCalls.overviewPath(org: "o", filter: f).contains("people=a&people=b"), "Team: several people are repeated parameters")
    f.owners = []; f.scope = "shared"
    expect(TeamCalls.listPath(org: "o", filter: f).contains("scope=shared") && !TeamCalls.listPath(org: "o", filter: f).contains("owners"), "Team: calls opened to me have their own scope")
    let mth = B.range(.month, ten, calendar: cal)
    expect(B.nearCalendar(mth, now: ten)?.start == ten.addingTimeInterval(-3 * 3600) && B.nearCalendar(B.range(.month, at(2026, 6, 1), calendar: cal), now: ten) == nil,
           "Team: a server that refuses a long calendar is asked for the hours near now, or not at all")
    expect([1, 2, 5, 11, 12, 21, 22, 25, 111].map { B.plural($0, lang: "uk") } == ["one", "few", "many", "many", "many", "one", "few", "many", "many"]
           && B.plural(21, lang: "en") == "many" && B.plural(1, lang: "en") == "one", "Team: the word after a number")

    // the organization of the side menu
    expect(B.orgs(chosen: "b", mine: ["p", "a", "b"], team: ["a", "b"]) == ["b"], "Team: the chosen organization alone")
    expect(B.orgs(chosen: "", mine: ["p", "a", "b"], team: ["a", "b"]) == ["a", "b"], "Team: All organizations is every one with a team")
    expect(B.orgs(chosen: "p", mine: ["p", "a", "b"], team: ["a", "b"]).isEmpty, "Team: one without a team shows no other one's people")
    expect(B.orgs(chosen: "left", mine: ["p", "a"], team: ["a"]) == ["a"], "Team: a choice that is not mine any more is All organizations")

    // several organizations as one team
    func shared(_ org: String, _ who: String, _ s: Date, _ title: String) -> TeamCalendar.Shared { var e = event(who, s, title); e.orgID = org; return e }
    let two = B.merge([.init(org: "o1", calls: [item("c1", "a", ten.addingTimeInterval(60), "Orbit weekly")], events: [shared("o1", "a", ten.addingTimeInterval(7200), "Vendor call")]),
                       .init(org: "o2", calls: [item("c5", "b", ten, "Demo")], granted: [item("c1", "a", ten.addingTimeInterval(60), "Orbit weekly")],
                             events: [shared("o2", "a", ten, "Orbit weekly"), shared("o2", "a", ten.addingTimeInterval(7200), "Vendor call"), shared("o2", "b", ten.addingTimeInterval(7200), "Vendor call")])], me: "me")
    expect(two.compactMap(\.callID).sorted() == ["c1", "c5"] && two.first { $0.callID == "c5" }?.orgID == "o2", "Team: a call opens in its own organization")
    expect(two.first { $0.callID == "c1" }.map { $0.orgID == "o1" && !$0.granted } == true, "Team: a call of my team stays the team's when another organization has it too")
    expect(two.filter { $0.callID == nil }.map(\.ownerID).sorted() == ["a", "b"], "Team: an event shared with two organizations is there once, one recorded in the other is not")
    expect(Set(two.map(\.id)).count == two.count, "Team: every row has its own id")
    expect(B.problem([], asked: 2) == nil && B.problem([("Acme", "No connection"), ("Beta", "No connection")], asked: 2) == "No connection", "Team: the same trouble everywhere is said once")
    expect(B.problem([("Acme", "Too fast")], asked: 2) == "Acme: Too fast" && B.problem([("Acme", "Too fast")], asked: 1) == "Too fast", "Team: trouble in one of several names it")
}
