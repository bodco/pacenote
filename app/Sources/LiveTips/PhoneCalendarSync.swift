import AppKit
import Combine
import LiveTipsCore
import SwiftUI

/// PB-29 (P1, owner 15.12): sends the person's own upcoming events of the calendars they ticked under Show on my phone to
/// the Pacenote server, for the phone web app, and the prepared Meeting Sheet of an upcoming event (decision 3a: the sheet
/// only, the same one call sync sends, never the Verbatim block, researched pages or the brief). Owner only. Rules, the
/// payload and the fake-server checks: LiveTipsCore/PhoneCalendar.swift, CoreChecks/PhoneCalendarChecks.swift.
///
/// Off until the person turns the switch on (Settings > Integrations > Calendars). With nothing ticked and nothing on the
/// server no request is made at all. Same cadence as TeamCalendarSync: a minute after the calendar changes and every 5
/// minutes; the same set goes again only after 6 hours. Switching off, unticking everything and signing out send an empty
/// set once. A sheet the person takes back (switch off, sign-out, calendar unticked, Not my call, project sync off or
/// private by default, project moved to M2 or M3) is deleted on the server first. Logs hold a status code only, never a
/// title, a link or a sheet.
///
/// PB-384: the events go 7 days ahead (3 hours back), from this pass's own calendar read (`CalendarService.readAhead`),
/// not `CalendarService.events` (36 hours, for Home, Up next and the rest). The read runs only with the switch on and a
/// calendar ticked, at most every `PhoneCalendar.readEvery` (at once when the calendar changed), never during a live call
/// (the last read is used). A read that did not finish keeps the last good rows; with none yet nothing is sent and nothing
/// is revoked.
@MainActor
final class PhoneCalendarSync {
    static let shared = PhoneCalendarSync()

    private var lastGood: [CalendarService.CalEvent]?     // PB-384: the last complete read of the phone window
    private var lastReadAt: Date?
    private var freshWanted = false                       // the calendar changed since the last read
    private var seenIDs: Set<String> = []

    private var started = false
    private var timer: Timer?
    private var eventsSub: AnyCancellable?
    private var running = false
    private var inflight: Task<Void, Never>?
    private var signingOutAt: Date?
    private var hold: TeamCalendar.Hold?
    private var sheetHold: TeamCalendar.Hold?
    private var dropHold: TeamCalendar.Hold?

    static var me: String { PacenoteAccount.shared.session?.email ?? "" }
    /// The switch of the signed-in account (per account, off when never set). Setting it syncs a few seconds later.
    static var enabled: Bool {
        get { PhoneCalendar.enabled(UserDefaults.standard.object(forKey: PhoneCalendar.enabledKey), me: me) }
        set {
            let d = PhoneCalendar.storingEnabled(newValue, me: me, into: UserDefaults.standard.object(forKey: PhoneCalendar.enabledKey))
            UserDefaults.standard.set(d, forKey: PhoneCalendar.enabledKey); shared.soon()
        }
    }
    /// The calendars this account ticked under Show on my phone (never the team lead ticks).
    static var ticked: Set<String> {
        get { TeamCalendar.ticked(UserDefaults.standard.object(forKey: PhoneCalendar.calendarsKey), me: me) }
        set {
            let d = TeamCalendar.storing(newValue, me: me, into: UserDefaults.standard.object(forKey: PhoneCalendar.calendarsKey))
            UserDefaults.standard.set(d, forKey: PhoneCalendar.calendarsKey); shared.soon()
        }
    }

    private static var demo: Bool { SheetShots.active || ProcessInfo.processInfo.environment["LT_SUPPORT_DIR"] != nil }

    func start() {
        guard !started, !Self.demo else { return }
        started = true
        eventsSub = CalendarService.shared.$events.dropFirst().debounce(for: .seconds(60), scheduler: DispatchQueue.main)
            .sink { evs in MainActor.assumeIsolated { PhoneCalendarSync.shared.calendarChanged(Set(evs.map(\.id))); PhoneCalendarSync.shared.sync() } }
        timer = Timer.scheduledTimer(withTimeInterval: 300, repeats: true) { _ in let span = ActionTrail.span(UITimerPolicy.tickName("phone_calendar")); defer { span.end() }
            MainActor.assumeIsolated { PhoneCalendarSync.shared.sync() }
        }
    }

    /// PB-363: a sync now, for a preparation asked for on the phone: waits for one that is running, then syncs and waits
    /// for it. The sheet goes through the same pass as always (`PhoneCalendar.run`), so its record is kept and a later
    /// switch-off or sign-out revokes it.
    func syncNow() async {
        await inflight?.value
        sync()
        await inflight?.value
    }

    /// PB-363: the hash of this event's sheet the server took from this Mac (the record of this account), nil when none.
    func sheetHash(eventKey: String) -> String? {
        let who = PacenoteAccount.shared.session?.email ?? ""
        return loadState(who).sheets[eventKey]
    }

    /// PB-384: the 36-hour list changed (a meeting added, moved or removed): the next pass reads the phone window again
    /// instead of waiting for `readEvery`. The list is published every minute, so only a real change counts.
    private func calendarChanged(_ ids: Set<String>) {
        if ids != seenIDs { seenIDs = ids; freshWanted = true }
    }

    private var callOn: Bool { LiveStatusStore.shared.isLive || CallEngine.shared.isRunning }

    /// PB-384: the calendar rows of the phone window: a new read when `PhoneCalendar.reads` says so, else the last
    /// complete one. Nil: no complete read yet.
    private func aheadRows(on: Bool, ticked: Set<String>, force: Bool) async -> [CalendarService.CalEvent]? {
        let now = Date()
        guard PhoneCalendar.reads(on: on, ticked: ticked, callOn: callOn, lastAt: lastReadAt?.timeIntervalSince1970,
                                  now: now.timeIntervalSince1970, force: force || freshWanted) else { return lastGood }
        freshWanted = false
        lastReadAt = now
        let r = await CalendarService.shared.readAhead(from: now.addingTimeInterval(-PhoneCalendar.pastWindow),
                                                       to: now.addingTimeInterval(PhoneCalendar.aheadWindow))
        if r.complete { lastGood = r.events } else { AppLog.app("phone calendar: read not complete, the last set stays") }
        return lastGood
    }

    /// PB-384 (PB-363): the row of an event the phone asked about, also past 36 hours: the 36-hour list, then the last
    /// phone read, then one fresh read (a request never comes during a live call).
    func event(key: String, userID: String) async -> CalendarService.CalEvent? {
        func look(_ rows: [CalendarService.CalEvent]) -> CalendarService.CalEvent? {
            PhoneCalendar.find(rows, key: key, userID: userID, sourceKey: { $0.uid ?? $0.id }, start: { $0.start })
        }
        if let e = look(CalendarService.shared.events) ?? look(lastGood ?? []) { return e }
        return look(await aheadRows(on: Self.enabled, ticked: Self.ticked, force: true) ?? [])
    }

    func soon() {
        guard started else { return }
        DispatchQueue.main.asyncAfter(deadline: .now() + 5) { MainActor.assumeIsolated { PhoneCalendarSync.shared.sync() } }
    }

    private func loadState(_ who: String) -> PhoneCalendar.State {
        let d = UserDefaults.standard
        return PhoneCalendar.State(sent: PhoneCalendar.Sent.read(d.string(forKey: PhoneCalendar.sentKey(who))),
                                   sheets: (d.dictionary(forKey: PhoneCalendar.sheetsKey(who)) as? [String: String]) ?? [:],
                                   hold: hold, sheetHold: sheetHold, dropHold: dropHold)
    }

    private func save(_ s: PhoneCalendar.State, who: String) {
        let d = UserDefaults.standard
        if let t = s.sent { d.set(t.stored, forKey: PhoneCalendar.sentKey(who)) } else { d.removeObject(forKey: PhoneCalendar.sentKey(who)) }
        if s.sheets.isEmpty { d.removeObject(forKey: PhoneCalendar.sheetsKey(who)) } else { d.set(s.sheets, forKey: PhoneCalendar.sheetsKey(who)) }
        hold = s.hold; sheetHold = s.sheetHold; dropHold = s.dropHold
    }

    /// Before signing out: the set the server holds from this account is emptied. Best effort; never in demo mode.
    func signingOut() async {
        guard !Self.demo else { return }
        signingOutAt = Date()
        await inflight?.value
        let acct = PacenoteAccount.shared
        let who = acct.session?.email ?? ""
        let st = loadState(who)
        guard acct.signedIn, st.sent != nil || !st.sheets.isEmpty else { return }
        // the switch counts as off: every recorded sheet is revoked, then the empty set goes
        let input = PhoneCalendar.Input(account: who, userID: acct.session?.userID ?? "", on: false, ticked: [], rows: [], sheets: [:], now: Date())
        let out = await PhoneCalendar.run(input, from: st, send: { step in
            guard let r = try? await acct.api(step.method, step.path, body: step.method == "DELETE" ? nil : step.body) else { return nil }
            return (r.1, r.0)
        }, log: { AppLog.app("phone calendar: server " + $0) })
        save(out, who: who)
        signingOutAt = Date()
    }

    /// The event's project and the folder of its preparations, by the same rule Up next uses.
    private func project(of ev: CalendarService.CalEvent) -> (project: Project, live: String, title: String)? {
        let m = StartCallModel()
        m.applyEvent(ev, scanDisk: false)
        guard m.target.hasPrefix("project:"), let root = m.root,
              let p = ProjectRegistryStore.shared.registry.projects.first(where: { "project:" + $0.slug == m.target }) else { return nil }
        return (p, (root as NSString).appendingPathComponent("live"), m.effectiveTitle)
    }

    func sync() {
        let acct = PacenoteAccount.shared
        guard started, !running, acct.signedIn else { return }
        guard TeamCalendar.maySync(signingOutAt: signingOutAt, now: Date()) else { return }
        let who = acct.session?.email ?? "", userID = acct.session?.userID ?? ""
        guard !who.isEmpty, !userID.isEmpty else { return }
        let now = Date()
        let on = Self.enabled, ticked = Self.ticked
        let before = loadState(who)
        if !on && before.sent == nil && before.sheets.isEmpty { return }   // off and nothing on the server: no request, nothing read
        running = true
        inflight = Task { @MainActor in
            defer { running = false; inflight = nil }
            // PB-384: the phone window's own read (7 days); with the switch off or nothing ticked no read at all, and the
            // pass needs no rows (it empties the set and revokes). Nil: no complete read yet, the pass sends nothing.
            let read: [CalendarService.CalEvent]? = on && !ticked.isEmpty ? await aheadRows(on: on, ticked: ticked, force: false) : []
            let calRows = read ?? []
            let cal = CalendarService.shared
            // all the calendar's rows go to the pass (it selects), so a sheet of an unticked or hidden event is revoked
            let rows = calRows.map {
                PhoneCalendar.Item(source: TeamCalendar.Source(title: $0.title, start: $0.start, end: $0.end, attendees: $0.attendees.count,
                                                               link: $0.link, calendars: $0.calKeys, hidden: cal.isHidden($0)),
                                   sourceKey: $0.uid ?? $0.id)
            }
            let selected = PhoneCalendar.select(rows, on: on, ticked: ticked, now: now)
            // the event rows by their key (an occurrence of a series has its own)
            var events: [String: CalendarService.CalEvent] = [:]
            for e in calRows {
                let k = PhoneCalendar.eventKey(userID: userID, sourceKey: e.uid ?? e.id, start: e.start)
                events[k] = events[k] ?? e
            }
            let selectedKeys = Set(selected.map { PhoneCalendar.key($0, userID: userID) })
            var located: [String: (project: Project, live: String, title: String)] = [:]
            for it in selected {
                let k = PhoneCalendar.key(it, userID: userID)
                if let ev = events[k], let p = project(of: ev) { located[k] = p }
            }
            var items = rows
            var sheetFiles: [String: String] = [:]                    // event key -> the sheet file to read
            for i in items.indices {
                let k = PhoneCalendar.key(items[i], userID: userID)
                guard selectedKeys.contains(k) else { continue }
                // a project that does not sync, or is private by default: the event goes without project_id and without a sheet, nothing is registered
                guard let loc = located[k],
                      PhoneCalendar.projectGoes(syncs: CallSyncService.shared.syncsForPhone(loc.project), privateByDefault: loc.project.privateByDefault),
                      let pid = await CallSyncService.shared.projectIDForPhone(loc.project) else { continue }
                items[i].projectID = pid
                items[i].mode = CallSyncService.shared.mode(of: loc.project)
                if PhoneCalendar.uploadsSheet(mode: items[i].mode), items[i].source.end > now, let ev = events[k] {
                    sheetFiles[k] = CallLayout.sidecar(SheetRunner.baseName(live: loc.live, date: ev.start, title: loc.title), ".sheet.json")
                }
            }
            // the files are read off the main thread
            let files = sheetFiles
            let sheets = await Task.detached(priority: .utility) { () -> [String: Data] in
                var out: [String: Data] = [:]
                for (k, p) in files { if let d = FileManager.default.contents(atPath: p) { out[k] = d } }
                return out
            }.value
            let input = PhoneCalendar.Input(account: who, userID: userID, on: on, ticked: ticked, rows: items, sheets: sheets, now: now,
                                            readOK: read != nil)
            let st = await PhoneCalendar.run(input, from: loadState(who), send: { step in
                guard let r = try? await acct.api(step.method, step.path, body: step.method == "DELETE" ? nil : step.body) else { return nil }
                return (r.1, r.0)
            }, log: { AppLog.app("phone calendar: server " + $0) })
            save(st, who: who)
        }
    }
}

/// The Settings box: the switch and, calendar by calendar, what goes to the phone.
struct PhoneCalendarList: View {
    @ObservedObject var cal = CalendarService.shared
    @ObservedObject var google = GoogleService.shared
    @ObservedObject private var acct = PacenoteAccount.shared
    @State private var rev = 0
    private var current: Set<String> { _ = rev; return PhoneCalendarSync.ticked }

    var body: some View {
        let ticked = current
        let mac = Dictionary(grouping: cal.calendars, by: { $0.source.title })
        let goo = Dictionary(grouping: google.calendars, by: { $0.account })
        VStack(alignment: .leading, spacing: 10) {
            Text(L("phonecal.show")).font(PN.Font.caption.weight(.semibold)).foregroundStyle(PN.C.text2)
            ForEach(mac.keys.sorted(), id: \.self) { acc in
                group(acc, ticked, (mac[acc] ?? []).map { (TeamCalendar.macKey($0.calendarIdentifier), $0.title, Color(nsColor: $0.color ?? .systemBlue)) })
            }
            ForEach(goo.keys.sorted(), id: \.self) { acc in
                group(L("teamcal.googleAccount", ["account": acc]), ticked,
                      (goo[acc] ?? []).map { (TeamCalendar.googleKey($0.id), $0.title, Color(nsColor: NSColor(hex: $0.color) ?? .systemBlue)) })
            }
        }
    }

    private func group(_ title: String, _ ticked: Set<String>, _ rows: [(key: String, title: String, color: Color)]) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(title).font(PN.Font.caption.weight(.semibold)).foregroundStyle(PN.C.text3)
            ForEach(rows, id: \.key) { r in
                Toggle(isOn: Binding(get: { ticked.contains(r.key) }, set: { on in
                    var t = PhoneCalendarSync.ticked
                    if on { t.insert(r.key) } else { t.remove(r.key) }
                    PhoneCalendarSync.ticked = t; rev += 1
                })) {
                    HStack(spacing: 6) {
                        Circle().fill(r.color).frame(width: 8, height: 8)
                        Text(r.title).lineLimit(1)
                    }
                }
                .toggleStyle(.pnCheckbox)
                .accessibilityLabel(L("phonecal.showOne", ["calendar": r.title]))
            }
        }
    }
}
