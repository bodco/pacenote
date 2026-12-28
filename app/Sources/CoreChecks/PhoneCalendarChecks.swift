import Foundation
import LiveTipsCore

/// PB-384: the fake servers refuse what the real one refuses (422 for the whole request): an event_key off the server's
/// pattern (openapi.yaml `^[0-9a-f]{64}$`), in the set or in a sheet path; a field the server's EventIn does not have
/// (pwa.py, extra fields forbidden) or a required one missing; one event_key twice in the set.
let phoneServerEventFields: Set<String> = ["event_key", "title", "starts_at", "ends_at", "attendee_count", "link", "project_id"]
func phoneServerRefusesKey(_ s: PhoneCalendar.Step) -> Bool {
    switch s.kind {
    case .sheet(let k), .dropSheet(let k): return !PhoneCalendar.Contract.validKey(k)
    case .events:
        let evs = (((try? JSONSerialization.jsonObject(with: s.body)) as? [String: Any])?["events"] as? [[String: Any]]) ?? []
        let keys = evs.map { $0["event_key"] as? String ?? "" }
        return !keys.allSatisfy(PhoneCalendar.Contract.validKey) || Set(keys).count != keys.count
            || !evs.allSatisfy { Set($0.keys).isSubset(of: phoneServerEventFields) && Set(["event_key", "title", "starts_at", "ends_at"]).isSubset(of: Set($0.keys)) }
    }
}

/// PB-29 P1 (Mac side): the phone calendar upload. A fake server stands in for the server's /v1/me/events routes
/// (PhoneCalendar.Contract, PB-384: the paths and the key as pacenote-server's openapi.yaml states them).
func phoneCalendarPB29() {
    typealias P = PhoneCalendar
    let t0 = Date(timeIntervalSince1970: 1_800_000_000)
    let work = TeamCalendar.macKey("EK-WORK"), home = TeamCalendar.macKey("EK-HOME")
    let me = "Mike@Example.com", uid = "user-mike-1"
    func item(_ title: String, in cals: [String], start: Date? = nil, hours: Double = 0.5, people: Int = 2, link: String? = nil,
              project: String? = nil, hidden: Bool = false, src: String? = nil) -> P.Item {
        let s = start ?? t0.addingTimeInterval(3600)
        return P.Item(source: TeamCalendar.Source(title: title, start: s, end: s.addingTimeInterval(hours * 3600), attendees: people,
                                                   link: link, calendars: cals, hidden: hidden),
                      sourceKey: src ?? "uid-" + title, projectID: project)
    }

    // the setting: off until turned on, per account, never the team ticks
    expect(!P.enabled(nil, me: me) && !P.enabled([String: Bool](), me: me), "PB-29: the phone switch is off when never set")
    let on = P.storingEnabled(true, me: me, into: nil)
    expect(P.enabled(on, me: me) && P.enabled(on, me: " mike@example.com ") && !P.enabled(on, me: "emily@example.com") && !P.enabled(on, me: ""),
           "PB-29: the switch belongs to the account (lowercased), another account and signed out see it off")
    expect(P.storingEnabled(false, me: me, into: on).isEmpty, "PB-29: switching off removes the entry")
    expect(P.calendarsKey != TeamCalendar.calendarsKey && P.enabledKey != TeamCalendar.enabledKey, "PB-29: its own keys, the team ticks are never read")

    // which events go
    let call = item("Orbit weekly", in: [work], start: t0.addingTimeInterval(10 * 3600), link: "https://meet.google.com/abc-defg-hij?authuser=mike@example.com", project: "srv-p1")
    let home1 = item("Dentist", in: [home])
    let hid = item("Not mine", in: [work], hidden: true)
    let past = item("Yesterday", in: [work], start: t0.addingTimeInterval(-86400))
    let farOut = item("Next month", in: [work], start: t0.addingTimeInterval(8 * 86400))
    let justBack = item("Just ended", in: [work], start: t0.addingTimeInterval(-2 * 3600))
    let all = [call, home1, hid, past, farOut, justBack]
    func titles(_ ticked: Set<String>, on: Bool = true) -> [String] { P.select(all, on: on, ticked: ticked, now: t0).map { $0.source.title } }
    expect(titles([work]) == ["Orbit weekly", "Just ended"], "PB-29: a ticked calendar goes inside -3 h .. +7 days (PB-384); hidden, older and later ones do not")
    expect(titles([]).isEmpty && titles([work], on: false).isEmpty, "PB-29: nothing ticked or the switch off: no events")
    expect(titles([work, home]) == ["Orbit weekly", "Dentist", "Just ended"], "PB-29: two ticked calendars")

    // the payload: the five team fields, event_key, project_id only for a syncing project
    let rows = P.select(all, on: true, ticked: [work], now: t0)
    let obj = (try? JSONSerialization.jsonObject(with: P.body(rows, userID: uid))) as? [String: Any]
    let evs = (obj?["events"] as? [[String: Any]]) ?? []
    expect(evs.count == 2 && evs.allSatisfy { Set($0.keys).isSubset(of: P.fields) && P.fields.subtracting(["project_id"]).isSubset(of: Set($0.keys)) },
           "PB-29: only the five team fields plus event_key (and project_id)")
    let orbitRow = evs.first { $0["title"] as? String == "Orbit weekly" } ?? [:]
    let callEvent = TeamCalendar.event(call.source)
    expect(P.fields == phoneServerEventFields && orbitRow["starts_at"] as? String == callEvent["start"] as? String
           && orbitRow["ends_at"] as? String == callEvent["end"] as? String && orbitRow["attendee_count"] as? Int == 2
           && evs.allSatisfy { $0["start"] == nil && $0["end"] == nil && $0["attendees"] == nil },
           "PB-384: the fields go under the server's EventIn names (starts_at, ends_at, attendee_count)")
    let twice = [call, P.Item(source: call.source, sourceKey: call.sourceKey, projectID: call.projectID)]
    expect(((((try? JSONSerialization.jsonObject(with: P.body(twice, userID: uid))) as? [String: Any])?["events"] as? [Any]) ?? []).count == 1,
           "PB-384: one event twice (two ticked calendars) goes once: the server refuses a key twice")
    let byTitle = Dictionary(uniqueKeysWithValues: evs.map { ($0["title"] as? String ?? "", $0) })
    expect(byTitle["Orbit weekly"]?["project_id"] as? String == "srv-p1" && byTitle["Just ended"]?["project_id"] == nil,
           "PB-29: project_id only when the project syncs (none otherwise)")
    expect(byTitle["Orbit weekly"]?["link"] as? String == "https://meet.google.com/abc-defg-hij", "PB-29: the call link loses its query")
    expect(item("Chat", in: [work], link: "https://example.com/x").source.link == "https://example.com/x"
           && P.event(item("Chat", in: [work], link: "https://example.com/x"), userID: uid)["link"] is NSNull, "PB-29: a link that is not Meet, Zoom or Teams is dropped")
    let raw = String(data: P.body(rows, userID: uid), encoding: .utf8) ?? ""
    expect(!raw.contains("uid-Orbit") && !raw.contains(uid) && !raw.contains("authuser"), "PB-29: no source id, account id or link query in the body")
    expect(P.body(rows, userID: uid) == P.body(rows.reversed(), userID: uid), "PB-29: the same events make the same bytes")

    // the event key: stable, per occurrence, per account, says nothing
    let k1 = P.eventKey(userID: uid, sourceKey: "uid-a", start: t0)
    expect(k1 == P.eventKey(userID: uid, sourceKey: "uid-a", start: t0) && k1.count == 64, "PB-29: the same event keeps its key")
    expect(k1 != P.eventKey(userID: uid, sourceKey: "uid-a", start: t0.addingTimeInterval(7 * 86400)), "PB-29: a recurring event has a key per occurrence")
    expect(k1 != P.eventKey(userID: "user-emily-1", sourceKey: "uid-a", start: t0), "PB-29: another account gets another key")

    // the sheet: no Verbatim, never when off, not in the set, or no syncing project
    let sheet = Data(#"{"schema":"pacenote.sheet/1","id":"s1","title":"Orbit","blocks":[{"id":"b-my_focus","type":"my_focus","title":"Focus","visible":true,"only_if_data":false,"order":0,"edited_by_user":false,"facts":[]},{"id":"b-verbatim-aa11","type":"verbatim","title":"Script","visible":true,"only_if_data":false,"order":1,"edited_by_user":false,"facts":[],"verbatim":{"text":"PASTED-SECRET-7731"}}],"brief_md":"BRIEF-TEXT-9"}"#.utf8)
    let sb = String(data: P.sheetBody(sheet, on: true, inSet: true, projectID: "srv-p1") ?? Data(), encoding: .utf8) ?? ""
    expect(sb.contains("my_focus") && !sb.contains("PASTED-SECRET-7731") && !sb.contains("verbatim") && !sb.contains("BRIEF-TEXT-9"),
           "PB-29 (3a): the sheet goes without the Verbatim block and without a brief")
    expect(P.sheetBody(sheet, on: false, inSet: true, projectID: "srv-p1") == nil && P.sheetBody(sheet, on: true, inSet: false, projectID: "srv-p1") == nil
           && P.sheetBody(sheet, on: true, inSet: true, projectID: nil) == nil && P.sheetBody(sheet, on: true, inSet: true, projectID: "") == nil
           && P.sheetBody(nil, on: true, inSet: true, projectID: "srv-p1") == nil,
           "PB-29 (7a): switch off, event not in the set, project without sync, or no sheet: nothing is sent")

    // the whole flow against a fake server
    final class Fake {
        var log: [(String, Data)] = []
        var methods: [String] = []
        var status = 200
        var sheetStatus: Int?                       // another answer for the sheet uploads
        var dropStatus: Int?                        // another answer for the sheet revocations
        func put(_ s: P.Step) -> Int {
            log.append((s.path, s.body)); methods.append(s.method)
            if phoneServerRefusesKey(s) { return 422 }
            if case .sheet = s.kind, let c = sheetStatus { return c }
            if case .dropSheet = s.kind, let c = dropStatus { return c }
            return status
        }
    }
    func run(_ inp: P.Input, _ st: P.State, _ f: Fake) -> P.State {
        var out = st
        let sem = DispatchSemaphore(value: 0)
        Task {
            out = await P.run(inp, from: st, send: { step in
                let code = f.put(step)
                return code < 0 ? nil : (code, Data())
            })
            sem.signal()
        }
        sem.wait()
        return out
    }
    func input(on: Bool = true, ticked: Set<String>, rows: [P.Item], sheets: [String: Data] = [:], at: Date? = nil) -> P.Input {
        P.Input(account: me, userID: uid, on: on, ticked: ticked, rows: rows, sheets: sheets, now: at ?? t0)
    }
    let f = Fake()
    var st = P.State()
    st = run(input(ticked: [], rows: all), st, f)
    expect(f.log.isEmpty, "PB-29: nothing ticked and nothing on the server: no request at all")
    st = run(input(on: false, ticked: [work], rows: all), st, f)
    expect(f.log.isEmpty, "PB-29: the switch off from the start: no request at all")

    func ek(_ i: P.Item) -> String { P.key(i, userID: uid) }
    let sheets = [ek(call): sheet, ek(home1): sheet, ek(justBack): sheet]
    st = run(input(ticked: [work], rows: all, sheets: sheets), st, f)
    expect(f.log.count == 2 && f.log[0].0 == P.Contract.eventsPath, "PB-29: the set goes first, then one sheet")
    let orbitKey = P.key(call, userID: uid)
    expect(f.log[1].0 == P.Contract.sheetPath(eventKey: orbitKey), "PB-29: only the event with a syncing project gets its sheet (Just ended has no project)")
    let sent = String(data: f.log[1].1, encoding: .utf8) ?? ""
    expect(!sent.contains("PASTED-SECRET-7731"), "PB-29: the sheet on the wire has no Verbatim text")
    st = run(input(ticked: [work], rows: all, sheets: sheets, at: t0.addingTimeInterval(300)), st, f)
    expect(f.log.count == 2, "PB-29: nothing changed: no request for 6 hours")
    st = run(input(ticked: [work], rows: all, sheets: sheets, at: t0.addingTimeInterval(6 * 3600 + 60)), st, f)
    expect(f.log.count == 3 && f.log[2].0 == P.Contract.eventsPath, "PB-29: the same set again after 6 hours, the sheets not")
    var changed = sheets
    changed[ek(call)] = Data(#"{"schema":"pacenote.sheet/1","id":"s1","title":"Orbit v2","blocks":[]}"#.utf8)
    st = run(input(ticked: [work], rows: all, sheets: changed, at: t0.addingTimeInterval(6 * 3600 + 120)), st, f)
    expect(f.log.count == 4 && f.log[3].0 == P.Contract.sheetPath(eventKey: orbitKey), "PB-29: a changed sheet goes again, alone")
    // a sheet of an event that already ended is not uploaded
    let ended = item("Ended call", in: [work], start: t0.addingTimeInterval(-3600), project: "srv-p1")
    expect(P.sheetSteps(input(ticked: [work], rows: [ended], sheets: [ek(ended): sheet]), state: P.State()).isEmpty,
           "PB-29: a call that ended gets no sheet upload (3a: an upcoming call only)")

    // switching off revokes the uploaded sheet, then sends the empty set once, then nothing
    let n = f.log.count
    st = run(input(on: false, ticked: [work], rows: all, sheets: sheets, at: t0.addingTimeInterval(7 * 3600)), st, f)
    expect(f.log.count == n + 2 && f.methods[n] == "DELETE" && f.log[n].0 == P.Contract.sheetPath(eventKey: orbitKey) && f.log[n].1.isEmpty
           && f.methods[n + 1] == "PUT" && f.log[n + 1].0 == P.Contract.eventsPath,
           "PB-29 (fix 1): switching off deletes the uploaded sheet on the server first, then sends the empty set")
    expect((((try? JSONSerialization.jsonObject(with: f.log[n + 1].1)) as? [String: Any])?["events"] as? [Any])?.isEmpty == true && st.sent == nil && st.sheets.isEmpty,
           "PB-29: the empty set is empty and the record of what the server holds is cleared")
    st = run(input(on: false, ticked: [work], rows: all, at: t0.addingTimeInterval(8 * 3600)), st, f)
    expect(f.log.count == n + 2, "PB-29: and then no request again")

    // a server without the endpoint: held 6 hours, no error; a refusal for good holds that body; a network error retries
    let g = Fake(); g.status = 404
    var s2 = run(input(ticked: [work], rows: all, sheets: sheets), P.State(), g)
    expect(g.log.count == 1 && s2.sent == nil && P.notThereYet(404), "PB-29: a server without the endpoint takes nothing")
    s2 = run(input(ticked: [work], rows: all, sheets: sheets, at: t0.addingTimeInterval(1800)), s2, g)
    expect(g.log.count == 1, "PB-29: and is not asked again for 6 hours")
    s2 = run(input(ticked: [work], rows: all, sheets: sheets, at: t0.addingTimeInterval(6 * 3600 + 1)), s2, g)
    expect(g.log.count == 2, "PB-29: then it is tried again")
    let net = P.apply(P.eventsStep(input(ticked: [work], rows: all), state: P.State())!, status: nil, to: P.State(), account: me, now: 1)
    expect(net == P.State(), "PB-29: a network error changes nothing, the next sync tries again")

    // a server that takes the set but refuses sheets: the sheets are held apart, and switching off still empties the set
    let h2 = Fake(); h2.sheetStatus = 404
    var s3 = run(input(ticked: [work], rows: all, sheets: sheets), P.State(), h2)
    expect(h2.log.count == 2 && s3.sent != nil && s3.sheetHold != nil && s3.hold == nil, "PB-29: a refused sheet holds the sheets only")
    s3 = run(input(on: false, ticked: [work], rows: all, at: t0.addingTimeInterval(600)), s3, h2)
    expect(h2.log.count == 3 && h2.log[2].0 == P.Contract.eventsPath && s3.sent == nil,
           "PB-29: switching off still sends the empty set while sheets are held")
    // no network: nothing is recorded
    let netFake = Fake(); netFake.status = -1
    let s4 = run(input(ticked: [work], rows: all, sheets: sheets), P.State(), netFake)
    expect(s4 == P.State() && netFake.log.count == 1, "PB-29: no network: nothing is recorded, the next sync tries again")

    // decision 7a: a project goes only when it syncs and its calls are not private by default
    expect(P.projectGoes(syncs: true, privateByDefault: false) && !P.projectGoes(syncs: true, privateByDefault: true)
           && !P.projectGoes(syncs: false, privateByDefault: false), "PB-29 (7a): no project id and no sheet for a project that does not sync or is private by default")

    // PB-122 (SX3): M1, M2 and M3 projects side by side, and a project switched between modes
    let m1 = item("M1 call", in: [work], start: t0.addingTimeInterval(3600), project: "srv-m1")
    var m2 = item("M2 call", in: [work], start: t0.addingTimeInterval(7200), project: "srv-m2"); m2.mode = .server
    var m3 = item("M3 call", in: [work], start: t0.addingTimeInterval(10800), project: "srv-m3"); m3.mode = .serverCopy
    let sheetsM = Dictionary(uniqueKeysWithValues: [m1, m2, m3].map { (P.key($0, userID: uid), sheet) })
    let fm = Fake()
    var sm = run(input(ticked: [work], rows: [m1, m2, m3], sheets: sheetsM), P.State(), fm)
    let evsM = (((try? JSONSerialization.jsonObject(with: fm.log[0].1)) as? [String: Any])?["events"] as? [[String: Any]]) ?? []
    expect(fm.log.count == 2 && evsM.count == 3 && evsM.allSatisfy { $0["project_id"] != nil },
           "PB-122: the calendar upload carries all three events with their project in every mode")
    expect(fm.log[1].0 == P.Contract.sheetPath(eventKey: P.key(m1, userID: uid)) && sm.sheets.keys.sorted() == [P.key(m1, userID: uid)],
           "PB-122: only the M1 project's upcoming sheet is uploaded, nothing extra for M2 and M3")
    expect(P.sheetSteps(input(ticked: [work], rows: [m2, m3], sheets: sheetsM), state: P.State()).isEmpty
           && P.uploadsSheet(mode: .local) && !P.uploadsSheet(mode: .server) && !P.uploadsSheet(mode: .serverCopy),
           "PB-122: M2 and M3 never upload a sheet")
    var sw = m1; sw.mode = .server
    sm = run(input(ticked: [work], rows: [sw, m2, m3], sheets: sheetsM, at: t0.addingTimeInterval(60)), sm, fm)
    expect(fm.log.count == 3 && fm.methods[2] == "DELETE" && fm.log[2].0 == P.Contract.sheetPath(eventKey: P.key(m1, userID: uid)) && sm.sheets.isEmpty,
           "PB-122 (fix 1): a project switched to M2 deletes the sheet it uploaded as M1, uploads no more, and its record goes")
    sm = run(input(ticked: [work], rows: [m1, m2, m3], sheets: sheetsM, at: t0.addingTimeInterval(120)), sm, fm)
    expect(fm.log.count == 4 && fm.methods[3] == "PUT" && fm.log[3].0 == P.Contract.sheetPath(eventKey: P.key(m1, userID: uid)),
           "PB-122: switched back to M1 its sheet goes again, alone")
    expect(!(String(data: fm.log[3].1, encoding: .utf8) ?? "").contains("PASTED-SECRET-7731"), "PB-122: still no Verbatim text")

    // fix round 1 (review): a sheet the person took back is deleted on the server by the Mac, one case at a time
    let base = item("Board call", in: [work], start: t0.addingTimeInterval(5 * 3600), project: "srv-b1")
    let bk = P.key(base, userID: uid)
    func uploaded(_ fk: Fake) -> P.State {
        let s = run(input(ticked: [work], rows: [base], sheets: [bk: sheet]), P.State(), fk)
        expect(s.sheets.keys.sorted() == [bk] && fk.log.count == 2, "PB-29 (fix 1): the starting point has the sheet on the server")
        return s
    }
    func drops(_ fk: Fake) -> [String] { zip(fk.methods, fk.log).filter { $0.0 == "DELETE" }.map { $0.1.0 } }
    let cases: [(String, (inout P.Item, inout Set<String>, inout Bool) -> Void)] = [
        ("moved to M2", { r, _, _ in r.mode = .server }),
        ("moved to M3", { r, _, _ in r.mode = .serverCopy }),
        // the app gives a project id only when P.projectGoes, the same rule here
        ("call sync turned off for the project", { r, _, _ in if !P.projectGoes(syncs: false, privateByDefault: false) { r.projectID = nil } }),
        ("project made private by default", { r, _, _ in if !P.projectGoes(syncs: true, privateByDefault: true) { r.projectID = nil } }),
        ("calendar unticked", { _, t, _ in t = [home] }),
        ("hidden with Not my call", { r, _, _ in r.source.hidden = true }),
        ("switch turned off", { _, _, o in o = false }),
    ]
    for (name, change) in cases {
        let fk = Fake()
        var s = uploaded(fk)
        var r = base, tk: Set<String> = [work], o = true
        change(&r, &tk, &o)
        s = run(input(on: o, ticked: tk, rows: [r], sheets: [bk: sheet], at: t0.addingTimeInterval(60)), s, fk)
        expect(drops(fk) == [P.Contract.sheetPath(eventKey: bk)] && s.sheets.isEmpty
               && zip(fk.methods, fk.log).allSatisfy { $0.0 != "DELETE" || $0.1.1.isEmpty },
               "PB-29 (fix 1): \(name): exactly one DELETE of that sheet, no body, the record goes")
        let before = fk.log.count
        s = run(input(on: o, ticked: tk, rows: [r], sheets: [bk: sheet], at: t0.addingTimeInterval(120)), s, fk)
        expect(drops(fk).count == 1 && fk.log.count == before, "PB-29 (fix 1): \(name): and not again")
    }
    // the event left the calendar read (moved, deleted) or is over: its sheet is deleted too, the record never just goes
    let gone = Fake()
    var sg = uploaded(gone)
    sg = run(input(ticked: [work], rows: [], sheets: [:], at: t0.addingTimeInterval(60)), sg, gone)
    expect(drops(gone) == [P.Contract.sheetPath(eventKey: bk)] && sg.sheets.isEmpty, "PB-29 (fix 1): an event gone from the calendar gets one DELETE of its sheet")
    let aged = Fake()
    var sa = uploaded(aged)
    sa = run(input(ticked: [work], rows: [base], sheets: [:], at: base.source.start.addingTimeInterval(P.pastWindow + 60)), sa, aged)
    expect(drops(aged) == [P.Contract.sheetPath(eventKey: bk)] && sa.sheets.isEmpty, "PB-29 (fix 1): an event over for more than 3 hours gets one DELETE of its sheet")
    let lost = Fake()
    var sl = uploaded(lost)
    lost.dropStatus = 503
    sl = run(input(ticked: [work], rows: [], sheets: [:], at: t0.addingTimeInterval(60)), sl, lost)
    sl = run(input(on: false, ticked: [], rows: [], at: t0.addingTimeInterval(120)), sl, lost)
    expect(sl.sheets.keys.sorted() == [bk] && drops(lost).count == 2, "PB-29 (fix 1): a gone event whose DELETE failed stays recorded, so switching off still deletes it")
    // a failed DELETE keeps the record and is tried again; 404 means already gone; 405 holds 6 hours
    let flaky = Fake()
    var sf = uploaded(flaky)
    flaky.dropStatus = 503
    var off = base; off.mode = .server
    sf = run(input(ticked: [work], rows: [off], sheets: [bk: sheet], at: t0.addingTimeInterval(60)), sf, flaky)
    expect(sf.sheets.keys.sorted() == [bk], "PB-29 (fix 1): a DELETE answered 503 keeps the record")
    flaky.dropStatus = -1
    sf = run(input(ticked: [work], rows: [off], sheets: [bk: sheet], at: t0.addingTimeInterval(120)), sf, flaky)
    expect(sf.sheets.keys.sorted() == [bk] && drops(flaky).count == 2, "PB-29 (fix 1): no network keeps the record too")
    flaky.dropStatus = 404
    sf = run(input(ticked: [work], rows: [off], sheets: [bk: sheet], at: t0.addingTimeInterval(180)), sf, flaky)
    expect(sf.sheets.isEmpty && drops(flaky).count == 3, "PB-29 (fix 1): 404 on a DELETE: the sheet is already gone, the record goes")
    let closed = Fake()
    var sc = uploaded(closed)
    closed.dropStatus = 405
    sc = run(input(ticked: [work], rows: [off], sheets: [bk: sheet], at: t0.addingTimeInterval(60)), sc, closed)
    sc = run(input(ticked: [work], rows: [off], sheets: [bk: sheet], at: t0.addingTimeInterval(1800)), sc, closed)
    expect(sc.sheets.keys.sorted() == [bk] && drops(closed).count == 1 && sc.dropHold != nil && sc.sheetHold == nil,
           "PB-29 (fix 1): 405 on a DELETE holds the revocations 6 hours, keeps the record, never holds the uploads")
    closed.dropStatus = nil
    sc = run(input(ticked: [work], rows: [off], sheets: [bk: sheet], at: t0.addingTimeInterval(6 * 3600 + 120)), sc, closed)
    expect(sc.sheets.isEmpty && drops(closed).count == 2, "PB-29 (fix 1): and after 6 hours it is tried again")
    // signing out: the switch counts as off and no row is read, every recorded sheet is deleted, then the empty set
    let out = Fake()
    var so = uploaded(out)
    so = run(input(on: false, ticked: [], rows: [], at: t0.addingTimeInterval(60)), so, out)
    expect(out.methods.suffix(2) == ["DELETE", "PUT"] && out.log.last?.0 == P.Contract.eventsPath && so.sheets.isEmpty && so.sent == nil,
           "PB-29 (fix 1): sign-out deletes the sheet, then empties the set")
    // a sheet that was never uploaded is never deleted
    let never = Fake()
    _ = run(input(ticked: [work], rows: [off], sheets: [bk: sheet]), P.State(), never)
    expect(drops(never).isEmpty, "PB-29 (fix 1): nothing is deleted for a sheet the server never took")

    // the stored record
    let rec = P.Sent(hash: "ab12", at: 1_800_000_000)
    expect(P.Sent.read(rec.stored) == rec && P.Sent.read("") == nil && P.Sent.read("x|y") == nil, "PB-29: the record reads back")
    expect(P.sentKey(me) == "phoneCalSent.mike@example.com" && P.sheetsKey(me) == "phoneCalSheets.mike@example.com", "PB-29: records are per account")
}

/// PB-384: the phone upload holds 7 days ahead (it was 36 hours), from its own calendar read, at most 300 events, and a
/// read that did not finish removes nothing from the server.
func phoneCalendarPB384() {
    typealias P = PhoneCalendar
    let t0 = Date(timeIntervalSince1970: 1_800_000_000)
    let work = TeamCalendar.macKey("EK-WORK"), goo = TeamCalendar.googleKey("mike@example.com|primary")
    let me = "Mike@Example.com", uid = "user-mike-1"
    func item(_ title: String, in cals: [String] = [work], at start: Date, project: String? = nil, src: String? = nil) -> P.Item {
        P.Item(source: TeamCalendar.Source(title: title, start: start, end: start.addingTimeInterval(1800), attendees: 2,
                                           link: nil, calendars: cals, hidden: false),
               sourceKey: src ?? "uid-" + title, projectID: project)
    }
    func day(_ d: Double, _ h: Double = 0) -> Date { t0.addingTimeInterval(d * 86400 + h * 3600) }
    func titles(_ rows: [P.Item], on: Bool = true, ticked: Set<String> = [work, goo]) -> [String] {
        P.select(rows, on: on, ticked: ticked, now: t0).map { $0.source.title }
    }

    // the window: 3 hours back to 7 days ahead, Mac and Google calendars alike
    expect(P.aheadWindow == 7 * 86400 && P.pastWindow == 3 * 3600, "PB-384: the phone window is -3 h .. +7 days")
    let d2 = item("Day 2", at: day(1, 14)), d5 = item("Day 5 Google", in: [goo], at: day(5)), d7 = item("Day 7", at: day(7, -0.5))
    let edge = item("Edge", at: day(7)), d8 = item("Day 8", at: day(7, 12)), back = item("Back 4 h", at: day(0, -4))
    expect(titles([d2, d5, d7, edge, d8, back]) == ["Day 2", "Day 5 Google", "Day 7", "Edge"],
           "PB-384: day 2 to day 7 go (a Google calendar too), day 8 and older than 3 hours do not")
    expect(titles([d2, d5, d7], on: false).isEmpty && titles([d2, d5, d7], ticked: []).isEmpty, "PB-384: switch off or nothing ticked: nothing goes")

    // the event key: the whole SHA-256, the only form the server takes, the same vector as the PC's
    // test_calendar_share_win.py (VECTOR), so a Mac and a PC of one account make one key
    let vector = P.eventKey(userID: uid, sourceKey: "uid-a", start: t0)
    expect(vector == "f1c7b4032cfd4bcbaffea7cb96ed30058f1025c39c1f6a1f5d9f3a2483b21241", "PB-384: event_key is the shared test vector")
    expect(P.Contract.eventKeyPattern == "^[0-9a-f]{64}$" && P.Contract.validKey(vector) && vector.count == 64,
           "PB-384: event_key matches the server's pattern as openapi.yaml states it")
    expect(!P.Contract.validKey(String(vector.prefix(32))) && !P.Contract.validKey(vector.uppercased()) && !P.Contract.validKey(vector + "0"),
           "PB-384: a short, upper case or long key is not the server's")
    expect(P.key(d5, userID: uid) == P.eventKey(userID: uid, sourceKey: "uid-Day 5 Google", start: day(5)), "PB-384: an event 5 days ahead keeps its key")
    expect(P.Contract.eventsPath == "/v1/me/events" && P.Contract.sheetPath(eventKey: vector) == "/v1/me/events/" + vector + "/sheet",
           "PB-384: the Mac uploads to the server's /v1/me/events routes (the phone reads /v1/m)")

    // at most 300 events, the nearest first; the same 300 every time, so the set is not sent again for nothing
    expect(P.maxEvents == 300, "PB-384: the server takes at most 300 events")
    let many = (0..<301).map { item("Call \($0)", at: t0.addingTimeInterval(Double($0) * 1800)) }
    let picked = P.select(many, on: true, ticked: [work], now: t0)
    expect(picked.count == 300 && !picked.contains { $0.source.title == "Call 300" } && picked.contains { $0.source.title == "Call 0" },
           "PB-384: 301 events: 300 go, the farthest stays home")
    expect(P.body(picked, userID: uid) == P.body(P.select(many.reversed(), on: true, ticked: [work], now: t0), userID: uid),
           "PB-384: the same 300, the same bytes, in any order")
    let evs = (((try? JSONSerialization.jsonObject(with: P.body(picked, userID: uid))) as? [String: Any])?["events"] as? [Any]) ?? []
    expect(evs.count == 300, "PB-384: the body holds 300 events, never 301 (no 422 for the count)")
    let sameStart = (0..<302).map { item("Same \($0)", at: day(2), src: String(format: "s-%03d", $0)) }
    let a1 = P.select(sameStart, on: true, ticked: [work], now: t0), a2 = P.select(sameStart.reversed(), on: true, ticked: [work], now: t0)
    expect(a1.count == 300 && Set(a1.map(\.sourceKey)) == Set(a2.map(\.sourceKey)), "PB-384: a tie at the cap is broken the same way every time")

    // the fake server
    final class Fake {
        var methods: [String] = [], paths: [String] = []
        var bodies: [Data] = []
        func put(_ s: P.Step) -> Int {
            methods.append(s.method); paths.append(s.path); bodies.append(s.body)
            return phoneServerRefusesKey(s) ? 422 : 200
        }
    }
    func run(_ inp: P.Input, _ st: P.State, _ f: Fake) -> P.State {
        var out = st
        let sem = DispatchSemaphore(value: 0)
        Task { out = await P.run(inp, from: st, send: { (f.put($0), Data()) }); sem.signal() }
        sem.wait()
        return out
    }
    let sheet = Data(#"{"schema":"pacenote.sheet/1","id":"s5","title":"Orbit","blocks":[]}"#.utf8)
    let far = item("Orbit in 5 days", at: day(5), project: "srv-p1")
    let fk = P.key(far, userID: uid)
    func input(on: Bool = true, ticked: Set<String> = [work], rows: [P.Item], sheets: [String: Data] = [:], at: Date = t0, readOK: Bool = true) -> P.Input {
        P.Input(account: me, userID: uid, on: on, ticked: ticked, rows: rows, sheets: sheets, now: at, readOK: readOK)
    }
    let f = Fake()
    var st = run(input(rows: [d2, far], sheets: [fk: sheet]), P.State(), f)
    expect(f.paths == [P.Contract.eventsPath, P.Contract.sheetPath(eventKey: fk)] && st.sheets.keys.sorted() == [fk],
           "PB-384: an event 5 days ahead goes with its prepared sheet")
    // a set and a sheet refused (422) while the key was short are held by their hash only: with the right key they go at once
    let tt = t0.timeIntervalSince1970
    let heldBefore = P.State(hold: TeamCalendar.hold(after: 422, account: me, hash: "set-with-short-keys", now: tt - 60),
                             sheetHold: TeamCalendar.hold(after: 422, account: me, hash: "sheet-under-short-key", now: tt - 60))
    let again = Fake()
    let sa = run(input(rows: [d2, far], sheets: [fk: sheet]), heldBefore, again)
    expect(heldBefore.hold != nil && again.paths == [P.Contract.eventsPath, P.Contract.sheetPath(eventKey: fk)] && sa.sent != nil
           && sa.hold == nil && sa.sheetHold == nil && sa.sheets.keys.sorted() == [fk],
           "PB-384: a set and a sheet held after the short key's 422 are sent again once the key is right")

    // a failed or unfinished read: nothing goes and nothing is removed, not the set, not the sheet
    let n = f.paths.count
    st = run(input(rows: [], sheets: [:], at: t0.addingTimeInterval(7 * 3600), readOK: false), st, f)
    expect(f.paths.count == n && st.sent != nil && st.sheets.keys.sorted() == [fk],
           "PB-384: a Google calendar that did not answer (or no read yet): no empty set, no DELETE of a sheet")
    expect(P.eventsStep(input(rows: [], readOK: false), state: st) == nil && P.dropSteps(input(rows: [], readOK: false), state: st).isEmpty
           && P.sheetSteps(input(rows: [far], sheets: [fk: sheet], readOK: false), state: P.State()).isEmpty,
           "PB-384: an unfinished read makes no step at all")
    expect(P.fate(of: fk, input(rows: [], readOK: false)) == .keep, "PB-384: an unfinished read revokes no sheet")
    // the switch turned off still revokes and empties, read or not
    st = run(input(on: false, rows: [], at: t0.addingTimeInterval(8 * 3600), readOK: false), st, f)
    expect(Array(f.methods.suffix(2)) == ["DELETE", "PUT"] && f.paths.last == P.Contract.eventsPath && st.sent == nil && st.sheets.isEmpty,
           "PB-384: a switch turned off deletes the sheet and sends the empty set, no read needed")
    // a sheet whose event fell out of the 300 is revoked like one that left the window
    var big = many; big.append(item("Prepared far", at: day(6, 23), project: "srv-p1"))     // after all 301 others
    let pk = P.key(big.last!, userID: uid)
    expect(P.fate(of: pk, input(rows: big)) == .drop && P.fate(of: pk, input(rows: [big.last!])) == .keep,
           "PB-384: a sheet of an event left out by the 300 cap does not stay on the server")

    // when the Mac reads its calendars for the phone at all
    let t = t0.timeIntervalSince1970
    expect(!P.reads(on: false, ticked: [work], callOn: false, lastAt: nil, now: t, force: true), "PB-384: switch off: no wider read at all")
    expect(!P.reads(on: true, ticked: [], callOn: false, lastAt: nil, now: t, force: true), "PB-384: nothing ticked: no wider read")
    expect(!P.reads(on: true, ticked: [work], callOn: true, lastAt: nil, now: t, force: true)
           && !P.reads(on: true, ticked: [work], callOn: true, lastAt: t - 86400, now: t, force: false),
           "PB-384: during a live call no calendar request: the last read is used")
    expect(P.reads(on: true, ticked: [work], callOn: false, lastAt: nil, now: t, force: false), "PB-384: the first read happens")
    expect(!P.reads(on: true, ticked: [work], callOn: false, lastAt: t - 60, now: t, force: false)
           && P.reads(on: true, ticked: [work], callOn: false, lastAt: t - P.readEvery, now: t, force: false)
           && P.reads(on: true, ticked: [work], callOn: false, lastAt: t - 60, now: t, force: true),
           "PB-384: read again after readEvery, or at once when the calendar changed or the phone asked for an event")

    // a read is complete only when every source answered and is loaded
    expect(P.googleListed(loaded: true, accounts: [], listed: []) && P.googleListed(loaded: true, accounts: ["mike@example.com"], listed: ["mike@example.com"]),
           "PB-384: no Google account, or every account has its calendar list")
    expect(!P.googleListed(loaded: false, accounts: ["mike@example.com"], listed: ["mike@example.com"])
           && !P.googleListed(loaded: true, accounts: ["mike@example.com", "emily@example.com"], listed: ["mike@example.com"]),
           "PB-384: Google not loaded yet, or an account whose calendar list failed: not complete")
    expect(P.readComplete(eventKitReady: true, googleListed: true, googleAnswered: true)
           && !P.readComplete(eventKitReady: false, googleListed: true, googleAnswered: true)
           && !P.readComplete(eventKitReady: true, googleListed: false, googleAnswered: true)
           && !P.readComplete(eventKitReady: true, googleListed: true, googleAnswered: false),
           "PB-384: a failed Google read or a first macOS read not done: the read is not complete")

    // a phone request for an event 5 days ahead is found among the uploaded rows
    struct Row { var id: String; var uid: String?; var start: Date }
    let rows = [Row(id: "ek-1", uid: "uid-a", start: day(1)), Row(id: "g-5", uid: nil, start: day(5))]
    let want = P.eventKey(userID: uid, sourceKey: "g-5", start: day(5))
    expect(P.find(rows, key: want, userID: uid, sourceKey: { $0.uid ?? $0.id }, start: { $0.start })?.id == "g-5"
           && P.find(rows, key: "nope", userID: uid, sourceKey: { $0.uid ?? $0.id }, start: { $0.start }) == nil,
           "PB-384: a request for an event 5 days ahead finds its row by event_key")
}
