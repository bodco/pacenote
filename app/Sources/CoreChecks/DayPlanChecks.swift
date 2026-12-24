import Foundation
import LiveTipsCore

/// The Day screen: any day, calls side by side, the PM's choice between overlapping calls, a colour per project.
func dayPlanChecks() {
    typealias S = DayPlan.Slot
    var cal = Calendar(identifier: .gregorian)
    cal.timeZone = TimeZone(identifier: "Europe/Kyiv")!
    func at(_ d: Int, _ h: Int, _ m: Int = 0, month: Int = 11) -> Date {
        cal.date(from: DateComponents(year: 2026, month: month, day: d, hour: h, minute: m))!
    }
    func s(_ id: String, _ h: Int, _ m: Int, _ h2: Int, _ m2: Int, day: Int = 18) -> S { S(id: id, start: at(day, h, m), end: at(day, h2, m2)) }

    // days
    expect(DayPlan.bounds(at(25, 12, month: 10), calendar: cal).duration == 25 * 3600, "Day: the day the clock goes back has 25 hours")
    let week = DayPlan.strip(at(18, 15), calendar: cal)
    expect(week.map { cal.component(.day, from: $0) } == [16, 17, 18, 19, 20], "Day: the strip is Monday to Friday")
    var us = cal; us.firstWeekday = 1
    expect(DayPlan.strip(at(22, 9), calendar: us).map { us.component(.day, from: $0) } == [16, 17, 18, 19, 20, 22],
           "Day: a Sunday belongs to the week before it and shows only when it is open")
    expect(DayPlan.strip(at(18, 9), calls: [s("sat", 10, 0, 11, 0, day: 21)], calendar: cal).count == 6, "Day: a Saturday with a call shows")
    let night = S(id: "n", start: at(18, 23, 30), end: at(19, 0, 30))
    expect(DayPlan.on(at(18, 1), [night], calendar: cal).count == 1 && DayPlan.on(at(19, 1), [night], calendar: cal).isEmpty,
           "Day: a call over midnight is on the day it starts")
    expect(DayPlan.hours(at(18, 1), [], calendar: cal) == 9...17, "Day: an empty day shows 9 to 17")
    expect(DayPlan.hours(at(18, 1), [s("a", 7, 30, 8, 0), s("b", 18, 0, 19, 15)], calendar: cal) == 7...20, "Day: early and late calls fit")
    expect(DayPlan.hours(at(18, 1), [night], calendar: cal) == 9...24, "Day: a call over midnight ends the line at 24")

    // tasks by the day they are due (18.11.2026 is a Wednesday)
    let wed = at(18, 15)
    func due(_ d: Date?, _ done: Bool = false, _ now: Date? = nil, _ c: Calendar? = nil) -> DayDue { DayDue.of(d, done: done, now: now ?? wed, calendar: c ?? cal) }
    expect(due(at(17, 23, 59)) == .overdue && due(at(18, 9)) == .today && due(at(18, 23)) == .today, "Tasks: yesterday is overdue, today is today at any hour")
    expect(due(at(19, 0)) == .week && due(at(22, 23)) == .week && due(at(23, 0)) == .later, "Tasks: this week ends on Sunday")
    expect(due(at(22, 9), false, nil, us) == .week && due(at(23, 9), false, nil, us) == .later, "Tasks: the week ends on Sunday where weeks start on Sunday too")
    expect(due(at(23, 9), false, at(22, 9)) == .later && due(at(22, 9), false, at(22, 9)) == .today, "Tasks: on Sunday the next week is later")
    expect(due(nil) == .none && due(at(1, 9), true) == .done && due(nil, true) == .done, "Tasks: no date has its group, a done task is never overdue")

    // side by side
    let a = s("a", 10, 0, 11, 0), b = s("b", 10, 30, 11, 30), c = s("c", 11, 0, 12, 0), d = s("d", 12, 0, 13, 0)
    let l = DayPlan.lanes([d, c, b, a])
    expect(l["a"] == .init(column: 0, columns: 2) && l["b"] == .init(column: 1, columns: 2) && l["c"] == .init(column: 0, columns: 2),
           "Day: calls joined through a third one share two columns")
    expect(l["d"] == .init(column: 0, columns: 1), "Day: back to back is not an overlap, the call has the full width")
    expect(DayPlan.lanes([]).isEmpty, "Day: no calls, no columns")

    // which one are you joining
    var ch = DayPlan.Choices()
    let day = [a, b, c, d]
    expect(DayPlan.standing(d, among: day, choices: ch) == .alone, "Day: nothing at the same time, nothing to ask")
    expect(DayPlan.standing(a, among: day, choices: ch) == .ask(["b"]) && DayPlan.standing(b, among: day, choices: ch) == .ask(["a", "c"]),
           "Day: overlapping calls are both offered, none is chosen for the PM")
    ch.join(a, among: day)
    expect(DayPlan.standing(a, among: day, choices: ch) == .joined(["b"]) && DayPlan.standing(b, among: day, choices: ch) == .left("a"),
           "Day: the chosen call keeps the other one as a row to swap to")
    expect(DayPlan.standing(c, among: day, choices: ch) == .alone, "Day: a call that overlaps only a left one is not asked about")
    ch.join(b, among: day)
    expect(ch.joined.keys.sorted() == ["b"] && DayPlan.standing(a, among: day, choices: ch) == .left("b"), "Day: a swap takes the first choice back")
    let moved = S(id: "b2", start: at(18, 10, 15), end: at(18, 11, 15))
    expect(DayPlan.standing(a, among: [a, moved], choices: ch) == .ask(["b2"]), "Day: a moved meeting asks again")
    let back = (try? JSONEncoder().encode(ch)).flatMap { try? JSONDecoder().decode(DayPlan.Choices.self, from: $0) }
    expect(back == ch, "Day: the choice survives a restart")
    ch.prune(now: at(18, 12).addingTimeInterval(31 * 86400))
    expect(ch.joined.isEmpty, "Day: choices older than a month go")

    // a colour per project
    var p = ProjectColours()
    expect(p.assign(["orbit", "northwind", ""]) && p.slot("orbit") == 0 && p.slot("northwind") == 1 && p.slots.count == 2, "Day: projects take the palette in order")
    expect(!p.assign(["northwind", "orbit"]), "Day: a known project is left alone")
    p.set("orbit", to: 5); p.set("orbit", to: 99); p.set("orbit", to: 4)
    p.assign(["hiring"])
    expect(p.slot("orbit") == 5 && p.slot("northwind") == 1 && p.slot("hiring") == 0, "Day: the PM's colour stays, a new project takes a free one")
    p.assign((0..<8).map { "x\($0)" })
    expect(Set(p.slots.values) == Set(ProjectColours.automatic) && !p.slots.values.contains(4) && !p.slots.values.contains(6),
           "Day: every offered colour is used before one repeats, never the second blue or the second green")

    // PB-373: a project's colour is the PM's choice
    var q = ProjectColours()
    q.assign(["project:orbit", "project:northwind"])
    q.set("project:orbit", to: 7)
    expect(q.slot("project:orbit") == 7 && q.isChosen("project:orbit") && q.slot("project:northwind") == 1, "colours: the choice wins over the automatic colour")
    q.set("project:orbit", to: 4); q.set("project:orbit", to: 6); q.set("project:orbit", to: -1)
    expect(q.slot("project:orbit") == 7, "colours: the second blue and the second green are not offered")
    q.assign(["project:a", "project:b", "project:c", "project:d", "project:e"])
    expect(q.slots["project:orbit"] != nil && q.slot("project:orbit") == 7, "colours: a new project never changes a choice")
    q.set("project:orbit", to: nil)
    expect(!q.isChosen("project:orbit") && q.slot("project:orbit") != nil && ProjectColours.automatic.contains(q.slot("project:orbit")!), "colours: Automatic gives the colour up again")
    var firstSix = ProjectColours()
    firstSix.assign((1...6).map { "p\($0)" })
    expect((1...6).map { firstSix.slot("p\($0)") } == [0, 1, 2, 3, 5, 7], "colours: blue and green first, then terracotta, plum, mustard, brown")
    expect(ProjectColours.automatic == [0, 1, 2, 3, 5, 7], "colours: the offered order")

    // one key per project: the name or the slug
    let regP: [(slug: String, name: String)] = [("orbit", "Orbit Launch"), ("northwind", "Northwind Studio")]
    let regW = ["Mike Workspace"]
    expect(ProjectColours.key("Orbit Launch", projects: regP, workspaces: regW) == "project:orbit"
           && ProjectColours.key("orbit", projects: regP, workspaces: regW) == "project:orbit"
           && ProjectColours.key("ORBIT-launch", projects: regP, workspaces: regW) == "project:orbit", "colours: the name and the slug give one key")
    expect(ProjectColours.key("Mike Workspace", projects: regP, workspaces: regW) == "workspace:Mike Workspace"
           && ProjectColours.key("Emily Side Gig", projects: regP, workspaces: regW) == "name:emilysidegig"
           && ProjectColours.key("", projects: regP, workspaces: regW) == nil, "colours: a workspace, an unknown name, no project")
    expect(ProjectColours.key(ofProjectKey: "orbit") == "project:orbit" && ProjectColours.key(ofProjectKey: "other:x") == "name:x", "colours: the statistics keys map to the same keys")

    let twinP: [(slug: String, name: String)] = [("volt", "Volt Internal"), ("lumen-app", "Lumen")]
    expect(ProjectColours.key("Volt", projects: twinP, workspaces: ["Volt"]) == "workspace:Volt"
           && ProjectColours.key("volt", projects: twinP, workspaces: ["Volt"]) == "project:volt"
           && ProjectColours.key("Lumen", projects: twinP, workspaces: ["Volt"]) == "project:lumen-app"
           && ProjectColours.key("VOLT", projects: twinP, workspaces: ["Volt"]) == "project:volt", "colours: an exact workspace name comes before a project found without case")

    // a colour taken by hand frees itself from the project that had it automatically, when another one is free
    var h = ProjectColours()
    h.assign(["project:a", "project:b"])
    h.set("project:a", to: 1)
    expect(h.slot("project:a") == 1 && h.slot("project:b") == 0 && !h.isChosen("project:b"), "colours: the automatic one moves to a free colour")
    h.set("project:c", to: 1)
    expect(h.slot("project:a") == 1 && h.slot("project:b") == 0, "colours: two choices of one colour both stay")
    var full = ProjectColours()
    full.assign((1...6).map { "p\($0)" })
    full.set("p1", to: 1); full.set("p7", to: 2)
    expect(full.slot("p2") == 0 && full.slot("p3") == 2, "colours: with no free colour the automatic one stays")

    // an old file is folded: one key per project, no slot 4 or 6, the choices stay
    let old = Data(#"{"slots":{"project:orbit":0,"name:orbit":4,"name:Northwind Studio":1,"project:northwind":2,"name:solo":6,"project:late":3,"name:Emily Side Gig":7}}"#.utf8)
    var f = try! JSONDecoder().decode(ProjectColours.self, from: old)
    expect(f.version == 1, "colours: a file without a version is the old one")
    let canon: (String) -> String = { ProjectColours.canonical($0, projects: regP, workspaces: regW) }
    let folded = f.fold(canonical: canon)
    expect(folded, "colours: an old file changes when folded")
    expect(f.slots.keys.sorted() == ["name:emilysidegig", "name:solo", "project:late", "project:northwind", "project:orbit"], "colours: duplicate keys become one")
    expect(f.slot("project:orbit") == 0 && f.slot("project:northwind") == 2, "colours: the key written now keeps its colour")
    expect(!f.slots.values.contains(4) && !f.slots.values.contains(6) && f.slot("name:solo") != nil, "colours: a project on slot 4 or 6 gets an automatic colour")
    let again = f
    let second = f.fold(canonical: canon)
    expect(!second && f == again, "colours: folding again changes nothing")
    var keep = ProjectColours(slots: ["project:orbit": 6], chosen: ["project:northwind": 6])
    keep.fold(canonical: canon)
    expect(keep.slot("project:northwind") == 6 && keep.slot("project:orbit") != 6, "colours: the PM's own choice is never changed by the fold")
    let json = (try? JSONEncoder().encode(f)).flatMap { try? JSONDecoder().decode(ProjectColours.self, from: $0) }
    expect(json == f && json?.version == ProjectColours.currentVersion, "colours: the file survives a restart")
    expect(p.slot(nil) == nil && p.slot("unknown") == nil, "Day: a call without a project has no colour")
    let bad = try? JSONDecoder().decode(ProjectColours.self, from: Data(#"{"slots":{"a":42,"b":2}}"#.utf8))
    expect(bad?.slots == ["b": 2], "Day: a colour that is not in the palette is dropped")

    // what was recorded, and the call the screen opens on
    typealias R = DayPlan.Recording
    let calls = [(slot: s("sync", 9, 0, 9, 30), title: "team-sync"), (slot: s("a", 10, 0, 11, 0), title: "orbit-review"), (slot: s("b", 10, 30, 11, 30), title: "northwind")]
    let got = DayPlan.recordings([R(file: "1", title: "team-sync", start: at(18, 9, 2)), R(file: "2", title: "orbit-review", start: at(18, 9, 45)),
                                  R(file: "3", title: "renamed", start: at(18, 10, 40))], of: calls)
    expect(got == ["sync": "1", "a": "2"], "Day: a recording joins its call by title; a renamed one inside an overlap is not guessed")
    expect(DayPlan.recordings([R(file: "4", title: "renamed", start: at(18, 9, 5))], of: calls) == ["sync": "4"], "Day: a renamed call joins the only call at that time")
    let twice = DayPlan.recordings([R(file: "5", title: "team-sync", start: at(18, 9, 20)), R(file: "6", title: "team-sync", start: at(18, 9, 1))], of: calls)
    expect(twice == ["sync": "6"], "Day: of two recordings of one call the nearest to its start is the call's")
    let slots = calls.map(\.slot)
    expect(DayPlan.opening(slots, choices: .init(), now: at(18, 8)) == "sync" && DayPlan.opening(slots, choices: .init(), now: at(18, 10, 3)) == "a",
           "Day: the screen opens on the next call, also just after it began")
    expect(DayPlan.opening(slots, choices: .init(), now: at(18, 10, 20)) == "b" && DayPlan.opening(slots, choices: .init(), now: at(18, 10, 50)) == "b"
           && DayPlan.opening(slots, choices: .init(), now: at(18, 12)) == nil, "Day: later on the next one, then the one still going, then nothing")
    var left = DayPlan.Choices(); left.join(slots[1], among: slots)
    expect(DayPlan.opening(slots, choices: left, now: at(18, 10, 20)) == "a", "Day: a call left for another one is not opened by itself")
    let ctx = "\nParticipants: Mike, Emily"
    expect(DayContext.shown(ctx).isEmpty && DayContext.shown("a\n\nУчасники: Mike") == "a\n", "Day: the line of people is not shown in What matters today")
    expect(DayContext.stored("Agree the date", over: ctx) == "Agree the date\nParticipants: Mike, Emily"
           && DayContext.shown(DayContext.stored("two\n", over: ctx)) == "two\n", "Day: typing keeps the line of people in the context, and the text as typed")
    expect(DayContext.stored("Participants: Sarah", over: ctx) == "Participants: Sarah" && DayContext.stored("x", over: "") == "x", "Day: a line of people typed by hand wins")
}
