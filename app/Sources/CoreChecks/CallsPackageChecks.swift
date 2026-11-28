import Foundation
import LiveTipsCore
import PacenoteCallsCore

/// PB-145 stage 2: the calls package 0.2.0. The calendar of the day with ids in the lock's format, the brief freshness
/// rules (moved from the app, unchanged), the call ended event and the sync only through the host's server client,
/// and the AI routes (the package's order for a host app, Pacenote's own order unchanged through the adapter).
func callsPackagePB145s2() {
    calendarPB145s2()
    freshnessPB145s2()
    sessionPB145s2()
    syncPB145s2()
    aiRoutesPB145s2()
}

private final class FakeCalendar: CallCalendarSource {
    var all: [CallCalendarEvent]
    var asked: (Date, Date)?
    init(_ all: [CallCalendarEvent]) { self.all = all }
    func events(from start: Date, to end: Date) -> [CallCalendarEvent] { asked = (start, end); return all }
}

private final class FakeServer: CallServerClient {
    let baseURL: URL
    var sent: [URLRequest] = []
    init(_ base: String) { baseURL = URL(string: base)! }
    func send(_ request: URLRequest, done: @escaping @Sendable (Data?, HTTPURLResponse?, Error?) -> Void) {
        sent.append(request)
        done(Data("{}".utf8), HTTPURLResponse(url: request.url!, statusCode: 200, httpVersion: nil, headerFields: nil), nil)
    }
}

private final class FakeHost: CallHost {
    let storageRoot = FileManager.default.temporaryDirectory
    let currentUser: CallUser? = CallUser(id: "u1", name: "Sarah Miller")
    let currentOrg: CallOrg? = nil
    var server: CallServerClient?
    let displayName: String
    var calendar: CallCalendarSource?
    var aiRoutes: [CallAIRoute] = []
    var ended: [CallEndedEvent] = []
    var lines: [String] = []
    init(_ name: String) { displayName = name }
    func log(_ line: String) { lines.append(line) }
    func callEnded(_ event: CallEndedEvent) { ended.append(event) }
}

/// A host written for 0.1.0 (no calendar, routes or callEnded of its own) still builds and gets the defaults.
private final class OldHost: CallHost {
    let storageRoot = FileManager.default.temporaryDirectory
    let currentUser: CallUser? = nil
    let currentOrg: CallOrg? = nil
    let server: CallServerClient? = nil
    let displayName = "Old host"
    func log(_ line: String) {}
}

private func calendarPB145s2() {
    let start = Date(timeIntervalSince1970: 1_800_000_000)
    // the ids Pacenote gives a meeting: a host app reading the same event gets the same id (and the same lock)
    expect(CallCalendarEventID.mac(eventIdentifier: "EVT-1", start: start) == "EVT-1@1800000000"
           && CallCalendarEventID.mac(eventIdentifier: "EVT-1", start: start) == MeetingCallLock.calendarEventID(eventIdentifier: "EVT-1", start: start),
           "PB-145 s2 calendar: a Mac calendar id is the lock's id")
    let g = CallCalendarEventID.google(eventID: "abc123", start: start.addingTimeInterval(0.7))
    expect(g == "g:abc123@1800000000" && CallCalendarEventID.isGoogle(g) && !CallCalendarEventID.isGoogle("EVT-1@1800000000"),
           "PB-145 s2 calendar: a Google event id is g:<id>@<start seconds> (\(g))")
    expect(MeetingCallLock.key(calendarEventID: g) == g, "PB-145 s2 calendar: a Google id is a meeting key as it is")

    // the calendar of one day: overlapping events only, sorted, no duplicate id, no event without an id
    var cal = Calendar(identifier: .gregorian); cal.timeZone = TimeZone(identifier: "UTC")!
    let day = cal.date(from: DateComponents(year: 2026, month: 11, day: 30, hour: 12))!
    let d0 = cal.startOfDay(for: day)
    func ev(_ id: String, _ title: String, _ h: Double, _ len: Double) -> CallCalendarEvent {
        CallCalendarEvent(id: id, title: title, start: d0.addingTimeInterval(h * 3600), end: d0.addingTimeInterval((h + len) * 3600))
    }
    let src = FakeCalendar([ev("b@1", "Budget review", 14, 1), ev("a@1", "Standup", 9, 0.5), ev("a@1", "Standup copy", 9, 0.5),
                            ev("late@1", "Late night", 23.5, 1), ev("yday@1", "Yesterday", -3, 1), ev("eve@1", "Over midnight", -1, 2),
                            ev("  ", "No id", 10, 1), ev("tmr@1", "Tomorrow", 25, 1), ev("bad@1", "Ends first", 11, -1)])
    let got = CallCalendarDay.events(on: day, from: src, calendar: cal)
    expect(got.map(\.id) == ["eve@1", "a@1", "b@1", "late@1"], "PB-145 s2 calendar: the day's events in order (\(got.map(\.id)))")
    expect(got.first(where: { $0.id == "a@1" })?.title == "Standup", "PB-145 s2 calendar: the first of a duplicate id stays")
    expect(src.asked?.0 == d0 && src.asked?.1 == d0.addingTimeInterval(86400), "PB-145 s2 calendar: the source is asked for the whole day")
    expect(CallCalendarDay.events(on: day, from: nil).isEmpty, "PB-145 s2 calendar: no calendar, no events")
    let old = OldHost()
    expect(old.calendar == nil && old.aiRoutes.isEmpty, "PB-145 s2 host: a 0.1.0 host gets no calendar and no AI routes")
    old.callEnded(CallEndedEvent(callID: "c", calendarEventID: nil, startedAt: start, endedAt: start, transcript: nil))
}

private func freshnessPB145s2() {
    // the rules of rules/freshness.json, read the way the app reads them
    let rulesFile = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("rules/freshness.json")
    let o = ((try? JSONSerialization.jsonObject(with: (try? Data(contentsOf: rulesFile)) ?? Data())) as? [String: Any]) ?? [:]
    let rules = CallBriefFreshness.Rules(json: o)
    expect(!o.isEmpty && rules == CallBriefFreshness.Rules(), "PB-145 s2 fresh: rules/freshness.json gives the package defaults")
    let custom = CallBriefFreshness.Rules(json: ["ignore": ["x/"], "ignore_hidden": false, "max_files_scanned": 2, "stale_after_hours": 6.0])
    expect(custom.ignore == ["x/"] && !custom.hidden && custom.maxFiles == 2 && custom.staleHours == 6, "PB-145 s2 fresh: the rules file wins")

    // the stale rule: a change, or older than 24 h and the call on another day
    var cal = Calendar(identifier: .gregorian); cal.timeZone = TimeZone(identifier: "UTC")!
    let made = cal.date(from: DateComponents(year: 2026, month: 11, day: 28, hour: 9))!
    let nextDay = made.addingTimeInterval(86400)
    func stale(_ ch: [String], call: Date, now: Date) -> Bool {
        CallBriefFreshness.isStale(preparedAt: made, changes: ch, callDate: call, rules: rules, now: now, calendar: cal)
    }
    expect(stale(["a.md"], call: made, now: made.addingTimeInterval(60)), "PB-145 s2 fresh: a changed file makes it stale")
    expect(!stale([], call: nextDay, now: made.addingTimeInterval(24 * 3600)), "PB-145 s2 fresh: exactly 24 h is not old yet")
    expect(stale([], call: nextDay, now: made.addingTimeInterval(24 * 3600 + 1)), "PB-145 s2 fresh: older than 24 h, call on another day")
    expect(!stale([], call: made.addingTimeInterval(3600), now: made.addingTimeInterval(30 * 3600)), "PB-145 s2 fresh: old but the call is the same day")

    // the scan: files changed after the preparation, newest first; ignored folders and files, hidden files, single files
    let dir = FileManager.default.temporaryDirectory.appendingPathComponent("pb145s2-fresh-" + UUID().uuidString, isDirectory: true)
    defer { try? FileManager.default.removeItem(at: dir) }
    let fm = FileManager.default
    for sub in ["docs", "live", ".git", "node_modules"] { try? fm.createDirectory(at: dir.appendingPathComponent(sub), withIntermediateDirectories: true) }
    let at = Date().addingTimeInterval(-3600)
    func file(_ rel: String, _ when: Date) {
        let u = dir.appendingPathComponent(rel)
        try? Data("x".utf8).write(to: u)
        try? fm.setAttributes([.modificationDate: when], ofItemAtPath: u.path)
    }
    file("docs/new.md", at.addingTimeInterval(600)); file("docs/newer.md", at.addingTimeInterval(1200)); file("docs/old.md", at.addingTimeInterval(-600))
    file("live/call.md", at.addingTimeInterval(600)); file(".git/HEAD", at.addingTimeInterval(600)); file("node_modules/x.js", at.addingTimeInterval(600))
    file(".hidden.md", at.addingTimeInterval(600)); file(".DS_Store", at.addingTimeInterval(600))
    let single = fm.temporaryDirectory.appendingPathComponent("pb145s2-single-" + UUID().uuidString + ".md")
    defer { try? fm.removeItem(at: single) }
    try? Data("y".utf8).write(to: single)
    let ch = CallBriefFreshness.changes(since: at, roots: [dir.path, single.path, dir.path, "", "/nonexistent-pb145"], rules: rules)
        .map { ($0 as NSString).lastPathComponent }
    expect(Set(ch) == ["new.md", "newer.md", (single.path as NSString).lastPathComponent], "PB-145 s2 fresh: the changed files only (\(ch))")
    expect(ch.firstIndex(of: "newer.md")! < ch.firstIndex(of: "new.md")!, "PB-145 s2 fresh: newest first")
    let one = CallBriefFreshness.changes(since: at, roots: [dir.path], rules: CallBriefFreshness.Rules(maxFiles: 1))
    expect(one.count <= 1, "PB-145 s2 fresh: the scan stops after max_files_scanned (\(one.count))")
    let shown = CallBriefFreshness.changes(since: at, roots: [dir.path], rules: CallBriefFreshness.Rules(hidden: false))
    expect(shown.contains { $0.hasSuffix(".hidden.md") }, "PB-145 s2 fresh: hidden files count when the rules say so")

    // which call a preparation belongs to (Home's "prepared"): the boundaries of the old app code
    let call = made.addingTimeInterval(86400)
    let w = CallBriefFreshness.occurrenceWindow
    expect(CallBriefFreshness.occurrence(prepDate: call.addingTimeInterval(w - 1), callDate: call) == .fits
           && CallBriefFreshness.occurrence(prepDate: call.addingTimeInterval(-(w - 1)), callDate: call) == .fits, "PB-145 s2 owner: within 3 h fits")
    expect(CallBriefFreshness.occurrence(prepDate: call.addingTimeInterval(w), callDate: call) == .later, "PB-145 s2 owner: 3 h after is a later occurrence's")
    expect(CallBriefFreshness.occurrence(prepDate: call.addingTimeInterval(-w), callDate: call) == .earlier, "PB-145 s2 owner: 3 h before looks further")
    let held = made.addingTimeInterval(3600)
    expect(!CallBriefFreshness.isCurrent(made: held, lastHeld: held, now: call), "PB-145 s2 owner: written at the last held call is old")
    expect(CallBriefFreshness.isCurrent(made: held.addingTimeInterval(1), lastHeld: held, now: call.addingTimeInterval(30 * 86400)),
           "PB-145 s2 owner: written after the last held call is current, however old")
    expect(CallBriefFreshness.isCurrent(made: made, lastHeld: nil, now: made.addingTimeInterval(3 * 86400)), "PB-145 s2 owner: no held call, 3 days is current")
    expect(!CallBriefFreshness.isCurrent(made: made, lastHeld: nil, now: made.addingTimeInterval(3 * 86400 + 1)), "PB-145 s2 owner: no held call, older than 3 days is old")
}

private func sessionPB145s2() {
    let dir = FileManager.default.temporaryDirectory.appendingPathComponent("pb145s2-locks-" + UUID().uuidString, isDirectory: true)
    defer { try? FileManager.default.removeItem(at: dir) }
    let host = FakeHost("Host app"), other = FakeHost("Other app")
    let t0 = Date(timeIntervalSince1970: 1_800_000_000)
    let event = CallCalendarEventID.google(eventID: "abc", start: t0)
    guard case .success(let s) = CallSession.start(host: host, calendarEventID: " " + event + " ", callID: "call-1", at: t0, lockDirectory: dir) else {
        expect(false, "PB-145 s2 session: a call starts"); return
    }
    expect(s.holdsMeeting && s.calendarEventID == event, "PB-145 s2 session: the call holds its meeting (trimmed id)")
    if case .failure(let held) = CallSession.start(host: other, calendarEventID: event, lockDirectory: dir) {
        expect(held.holder == "Host app", "PB-145 s2 session: the same meeting in another host is refused with the holder's name")
    } else { expect(false, "PB-145 s2 session: the same meeting in another host is refused") }
    let transcript = URL(fileURLWithPath: "/tmp/pb145-call.md")
    let e = s.end(at: t0.addingTimeInterval(1800.6), transcript: transcript)
    expect(!s.holdsMeeting && host.ended == [e], "PB-145 s2 session: end frees the meeting and gives the host one call ended event")
    expect(e.callID == "call-1" && e.calendarEventID == event && e.durationS == 1800 && e.transcript == transcript && e.startedAt == t0,
           "PB-145 s2 session: the event says which call, which meeting, how long, which transcript")
    expect(s.end(at: t0.addingTimeInterval(9999)) == e && host.ended.count == 1, "PB-145 s2 session: a second end tells the host nothing new")
    if case .success(let again) = CallSession.start(host: other, calendarEventID: event, lockDirectory: dir) {
        expect(again.holdsMeeting, "PB-145 s2 session: the meeting is free after the end"); again.end()
        expect(other.ended.count == 1, "PB-145 s2 session: the other host gets its own event")
    } else { expect(false, "PB-145 s2 session: the meeting is free after the end") }
    if case .success(let free) = CallSession.start(host: host, calendarEventID: nil, lockDirectory: dir) {
        expect(!free.holdsMeeting && free.calendarEventID == nil, "PB-145 s2 session: a call without a calendar event takes no lock")
        expect(free.end(at: Date.distantPast).durationS == 0, "PB-145 s2 session: the length is never negative")
    } else { expect(false, "PB-145 s2 session: a call without a calendar event starts") }
}

private func syncPB145s2() {
    let server = FakeServer("https://server.example.test/api")
    func url(_ p: String, _ s: CallServerClient? = nil) -> String? {
        if case .success(let r) = CallServerSync.request(p, server: s ?? server) { return r.url?.absoluteString }
        return nil
    }
    expect(url("v1/calls/abc") == "https://server.example.test/api/v1/calls/abc" && url("/v1/calls/abc") == url("v1/calls/abc"),
           "PB-145 s2 sync: a path goes below the client's base URL (\(url("v1/calls/abc") ?? "nil"))")
    expect(url("v1/calls/abc", FakeServer("https://server.example.test/api/")) == "https://server.example.test/api/v1/calls/abc",
           "PB-145 s2 sync: a base URL with a trailing slash")
    for bad in ["", "https://other.example.test/v1/calls", "//other.example.test/v1", "v1/../admin", "v1/./calls", "v1//calls",
                "v1/calls?x=1", "v1/calls#a", "v1\\calls", "v1/calls/"] {
        if case .failure(let why) = CallServerSync.request(bad, server: server) { expect(why == .badPath(bad), "PB-145 s2 sync: \(bad) refused") }
        else { expect(false, "PB-145 s2 sync: \(bad) refused") }
    }
    if case .failure(let why) = CallServerSync.request("v1/calls/abc", server: nil) { expect(why == .noServer, "PB-145 s2 sync: no client, no request") }
    else { expect(false, "PB-145 s2 sync: no client, no request") }

    // a call ended in the host: it syncs through its client only (method, body, address of the client)
    final class Box: @unchecked Sendable { var value: Result<(Data?, HTTPURLResponse?), Error>? }
    let body = Data(#"{"duration_s":1800}"#.utf8)
    let got = Box()
    CallServerSync.send("v1/calls/call-1", json: body, server: server) { got.value = $0 }
    let r = server.sent.first
    expect(server.sent.count == 1 && r?.httpMethod == "PUT" && r?.httpBody == body && r?.url?.host == "server.example.test"
           && r?.value(forHTTPHeaderField: "Content-Type") == "application/json", "PB-145 s2 sync: sent through the host's client")
    if case .success(let (_, resp))? = got.value { expect(resp?.statusCode == 200, "PB-145 s2 sync: the client's answer reaches the caller") }
    else { expect(false, "PB-145 s2 sync: the client's answer reaches the caller") }
    let refused = Box()
    CallServerSync.send("v1/calls/call-1", server: nil) { refused.value = $0 }
    CallServerSync.send("https://other.example.test/x", server: server) { _ in }
    if case .failure(let e)? = refused.value { expect((e as? CallServerSync.Refused) == .noServer && server.sent.count == 1,
                                                "PB-145 s2 sync: without a client or with a full address nothing is sent") }
    else { expect(false, "PB-145 s2 sync: without a client nothing is sent") }
}

private func aiRoutesPB145s2() {
    let local = CallAIRoute(id: "local", kind: .localModel), claude = CallAIRoute(id: "claude-account", kind: .signedInAccount)
    let chatgpt = CallAIRoute(id: "chatgpt-account", kind: .signedInAccount), key = CallAIRoute(id: "claude-key", kind: .apiKey)
    let key2 = CallAIRoute(id: "openai-key", kind: .apiKey)
    // a host app: the model on this Mac, then the signed-in accounts, then the keys; each kind in the host's order
    let have = [key, chatgpt, local, key2, claude, key]
    expect(CallAIRoutePlan.order(job: .prep, available: have) == [local, chatgpt, claude, key, key2],
           "PB-145 s2 routes: local model, signed-in account, API key (\(CallAIRoutePlan.order(job: .prep, available: have).map(\.id)))")
    expect(CallAIRoutePlan.order(job: .after, available: have).first == local, "PB-145 s2 routes: the after-call job runs locally first")
    expect(CallAIRoutePlan.order(job: .tips, available: have) == [chatgpt, claude, key, key2], "PB-145 s2 routes: live tips never on the model on this Mac")
    expect(CallAIRoutePlan.order(job: .prep, available: []).isEmpty, "PB-145 s2 routes: no route, empty order")
    expect(CallAIRoutePlan.order(job: .tips, available: have, origin: .pacenote(order: [key2, local, key2])) == [key2, local, key2],
           "PB-145 s2 routes: Pacenote's own order is kept as it is")

    // the route report: which way answered, what failed before it
    var calls: [String] = []
    let rep = CallAIRouteReport.run(job: .prep, order: [local, claude, key]) { r in
        calls.append(r.id); return r == local ? .failed("error") : .answered
    }
    expect(calls == ["local", "claude-account"] && rep.answeredBy == claude, "PB-145 s2 report: stops at the first way that answers")
    expect(rep.line == "prep: answered by claude-account (signed-in account); tried before: local (error)", "PB-145 s2 report: \(rep.line)")
    let none = CallAIRouteReport.run(job: .tips, order: [key]) { _ in .failed("limit") }
    expect(none.answeredBy == nil && none.line == "tips: no route answered; tried before: claude-key (limit)", "PB-145 s2 report: \(none.line)")

    // the host gives its signed-in accounts as routes (the sign-in stays with the host)
    let host = FakeHost("Host app")
    host.aiRoutes = [key, claude]
    expect(CallAIRoutePlan.order(job: .prep, available: host.aiRoutes).first == claude, "PB-145 s2 routes: a host's signed-in account before its key")

    // Pacenote's adapter: the kinds of its routes, and the same order as before the package for every job and setting
    expect(AIRouteAdapter.kind("local") == .localModel && AIRouteAdapter.kind("code") == .signedInAccount && AIRouteAdapter.kind("codex") == .signedInAccount
           && ["api", "openai", "gemini"].allSatisfy { AIRouteAdapter.kind($0) == .apiKey }, "PB-145 s2 adapter: route kinds")
    expect(AIRouteAdapter.job("tips") == .tips && AIRouteAdapter.job("prep") == .prep && AIRouteAdapter.job("after") == .after,
           "PB-145 s2 adapter: jobs")
    let chains: [[AIChain.Entry]] = [AIChain.defaults(), AIChain.defaults(localOn: false),
                                     AIChain.defaultOrder.reversed().map { AIChain.Entry($0) },
                                     [AIChain.Entry("api", on: false), AIChain.Entry("local"), AIChain.Entry("codex")]]
    let conns: [Set<String>] = [[], ["local"], ["api", "code"], Set(AIChain.defaultOrder), ["codex", "gemini", "local"]]
    var same = 0, total = 0
    for job in AIChain.jobs + [AIChain.evidenceJob] {
        for chain in chains { for conn in conns { for chosen in AIChain.defaultOrder + ["unknown"] { for auto in [true, false] {
            total += 1
            if AIRouteAdapter.order(job: job, chosen: chosen, chain: chain, connected: conn, auto: auto)
                == AIChain.order(job: job, chosen: chosen, chain: chain, connected: conn, auto: auto) { same += 1 }
        } } } }
    }
    expect(total > 0 && same == total, "PB-145 s2 adapter: Pacenote's AI order is unchanged (\(same) of \(total))")
    var routes = AppConfig.AIRoutes()
    routes.prep = "codex"
    expect(routes.order("prep", connected: ["codex", "api", "local"]) == AIChain.order(job: "prep", chosen: "codex", chain: routes.chain,
           connected: ["codex", "api", "local"], auto: routes.autoSwitch), "PB-145 s2 adapter: Settings > AI's order goes through the package")
    let plain = AIRouteAdapter.report(job: "after_notes", chosen: "code", switchedTo: nil, ok: true)
    expect(plain.answeredBy?.id == "code" && plain.attempts.count == 1, "PB-145 s2 adapter: no switch, the chosen AI answered")
    let moved = AIRouteAdapter.report(job: "after_notes", chosen: "code", switchedTo: "api", ok: true)
    expect(moved.answeredBy?.id == "api" && moved.line == "after_notes: answered by api (API key); tried before: code (switched)",
           "PB-145 s2 adapter: \(moved.line)")
    expect(AIRouteAdapter.report(job: "after_notes", chosen: "code", switchedTo: "code", ok: false).answeredBy == nil,
           "PB-145 s2 adapter: a failed run has no answering route")
}
