import AppKit
import EventKit
import SwiftUI
import UserNotifications
import LiveTipsCore
import PacenoteCallsCore

/// 2026-10-27 (owner): calendars through macOS. The PM adds the Google and Microsoft accounts in System
/// Settings > Internet Accounts; Calendar syncs them and Live Tips reads every calendar of every account
/// through EventKit with one permission. No Google or Microsoft sign-in in the app itself.
/// Read only: Live Tips never creates, changes or deletes events.
@MainActor
final class CalendarService: ObservableObject {
    static let shared = CalendarService()

    enum Access { case unknown, granted, denied }

    struct CalEvent: Identifiable, Hashable {
        var id: String               // one occurrence: event id + start
        var seriesKey: String        // the same for every occurrence of a recurring event
        var title: String
        var start: Date
        var end: Date
        var calendar: String
        var account: String
        var color: NSColor
        var attendees: [String]      // names, the PM left out
        var link: String?            // Meet, Zoom or Teams link
        var recurring: Bool
        var emails: [String] = []    // 0.8.7 (I3): attendee emails for the CRM match (the PM left out); never written to files
        var uid: String? = nil       // 0.9.1: iCalendar UID, merges an EventKit copy with the same Google event
        var attachments: [String] = []   // 0.9.1: Drive links attached to the invitation (Google only)
        var meetCode: String? = nil  // 0.9.1: Google Meet code, finds the Meet record after the call
        var accounts: [String] = []  // 0.9.6: every connected account invited to this meeting (one row for all of them)
        var copies: [String] = []    // 0.9.6: ids of the same meeting in the other accounts, folded into this row
        /// PB-115: the calendars this meeting is in (its folded copies too), as TeamCalendar keys; an event goes to the
        /// team lead when one of them is ticked in Settings > Integrations > Calendars > Team.
        var calKeys: [String] = []
        var fromGoogle: Bool { CallCalendarEventID.isGoogle(id) }      // PB-145: the id format of PacenoteCalls
        /// This row or one of the copies folded into it (a plan saved before 0.9.6 may keep a copy's id).
        func has(_ other: String?) -> Bool { other.map { $0 == id || copies.contains($0) } ?? false }

        static func == (a: CalEvent, b: CalEvent) -> Bool { a.id == b.id }
        func hash(into h: inout Hasher) { h.combine(id) }

        var timeRange: String {
            let f = DateFormatter(); f.dateFormat = "HH:mm"
            return f.string(from: start) + "-" + f.string(from: end)
        }
        func overlaps(_ o: CalEvent) -> Bool { start < o.end && o.start < end && id != o.id }
        /// "in progress", "in 12 min", "ended 5 min ago" or "" (later).
        func relative(_ now: Date = ShotDemo.now) -> String {
            if start <= now && end > now { return "in progress" }
            let m = Int((start.timeIntervalSince(now) / 60).rounded())
            if m > 0 && m <= 90 { return "in \(m) min" }
            if end <= now { return "ended \(max(1, Int(now.timeIntervalSince(end) / 60))) min ago" }
            return ""
        }
    }

    @Published private(set) var access: Access = .unknown
    @Published private(set) var events: [CalEvent] = []          // from 3 h ago to 36 h ahead, no all-day, not declined (the phone reads 7 days apart: readAhead)
    @Published private(set) var calendars: [EKCalendar] = []
    @Published var excluded: Set<String> = Set(UserDefaults.standard.stringArray(forKey: "calExcluded") ?? []) {
        didSet { UserDefaults.standard.set(Array(excluded), forKey: "calExcluded"); refresh() }
    }
    @Published var hidden: Set<String> = Set(UserDefaults.standard.stringArray(forKey: "calHidden") ?? []) {
        didSet { UserDefaults.standard.set(Array(hidden.suffix(300)), forKey: "calHidden") }
    }
    /// Off by default (owner: the calendar already reminds; no double notifications).
    @Published var remind = UserDefaults.standard.bool(forKey: "calRemind") {
        didSet { UserDefaults.standard.set(remind, forKey: "calRemind"); if remind { askNotifications() } }
    }
    @Published var remindMinutes = max(1, UserDefaults.standard.object(forKey: "calRemindMin") as? Int ?? 2) {
        didSet { UserDefaults.standard.set(remindMinutes, forKey: "calRemindMin") }
    }

    let store = EKEventStore()
    private var reminded: Set<String> = []
    private var timer: Timer?

    private init() {
        updateAccess()
        NotificationCenter.default.addObserver(forName: .EKEventStoreChanged, object: store, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.refresh() }
        }
        timer = Timer.scheduledTimer(withTimeInterval: 60, repeats: true) { [weak self] _ in let span = ActionTrail.span(UITimerPolicy.tickName("calendar")); defer { span.end() }
            MainActor.assumeIsolated { self?.refresh(); self?.checkReminders() }
        }
        refresh()
    }

    func updateAccess() {
        let was = access
        switch EKEventStore.authorizationStatus(for: .event) {
        case .fullAccess, .authorized: access = .granted
        case .notDetermined: access = .unknown
        default: access = .denied
        }
        // PB-209: access switched on in System Settings reaches here without connect(); the store must be reset to see it
        if access == .granted && was != .granted && was != .unknown { store.reset() }
    }

    /// PB-209: what macOS says, kept apart from `access` (write-only is "denied" there, but needs its own words).
    private var auth: CalendarEmpty.Auth {
        switch EKEventStore.authorizationStatus(for: .event) {
        case .fullAccess, .authorized: return .full
        case .notDetermined: return .notAsked
        case .writeOnly: return .writeOnly
        default: return .denied
        }
    }

    /// PB-209: why Home may be empty for a calendar reason (nil = nothing wrong with the connection). Never in screenshot demo.
    var emptyCause: CalendarEmpty.Cause? {
        // PB-346: the calendar list now arrives from a background read; until the first one lands it is empty, which is not a problem
        if access == .granted && !firstReadDone && demo == nil { return nil }
        let kinds: [CalendarEmpty.SourceKind] = calendars.map {
            switch $0.source.sourceType {
            case .local: return .local
            case .subscribed: return .subscribed
            case .birthdays: return .birthdays
            default: return .account          // Exchange, CalDAV (Google, iCloud, others)
            }
        }
        return CalendarEmpty.cause(auth: auth, calendars: kinds, enabled: calendars.filter { !excluded.contains($0.calendarIdentifier) }.count,
                                   googleConnected: GoogleService.shared.connected, demo: demo != nil)
    }

    /// PB-209: the access cause alone (Settings pane): write-only stays write-only even when Google is connected in Pacenote.
    var accessCause: CalendarEmpty.Cause { auth == .writeOnly ? .writeOnly : .denied }

    /// PB-209: the button of a cause goes to the right place.
    func fix(_ cause: CalendarEmpty.Cause) {
        switch CalendarEmpty.action(cause) {
        case .requestAccess, .openPrivacy: connect()
        case .openInternetAccounts: Self.openInternetAccounts()
        case .openCalendarSettings: SettingsWindow.show(tab: "calendars")
        }
    }

    private static let privacyURL = "x-apple.systempreferences:com.apple.preference.security?Privacy_Calendars"

    /// Asks macOS for read access to the calendars (once); afterwards System Settings decides.
    func connect() {
        if access == .denied {
            // write-only: macOS may offer the upgrade to full access; the Privacy pane opens when it does not
            if auth == .writeOnly {
                store.requestFullAccessToEvents { [weak self] granted, _ in
                    DispatchQueue.main.async { MainActor.assumeIsolated {
                        self?.store.reset(); self?.updateAccess(); self?.refresh()
                        if !granted, let u = URL(string: Self.privacyURL) { NSWorkspace.shared.open(u) }
                    } }
                }
                return
            }
            if let u = URL(string: Self.privacyURL) { NSWorkspace.shared.open(u) }
            return
        }
        store.requestFullAccessToEvents { [weak self] granted, _ in
            // S5: macOS said no to the calendars
            if !granted { AnalyticsTracker.onMain { AnalyticsTracker.shared.error("calendar", "permission", provider: "apple") } }
            DispatchQueue.main.async { MainActor.assumeIsolated { self?.store.reset(); self?.updateAccess(); self?.refresh() } }
        }
    }

    /// Screenshot mode only: demo events instead of the Mac's calendars.
    private var demo: [CalEvent]?
    func useDemo(_ evs: [CalEvent]) { demo = evs; access = .granted; events = evs }

    /// 0.9.1: calendars come from macOS (EventKit) or from Google accounts connected in Pacenote, or both.
    var hasSource: Bool { access == .granted || GoogleService.shared.connected }

    func refresh() {
        if let d = demo { events = d; access = .granted; return }
        updateAccess()
        refreshGeneration += 1
        let gen = refreshGeneration
        guard access == .granted else {
            calendars = []
            events = Self.dedup(Self.merge(ek: [], google: GoogleService.shared.events))
            return
        }
        // PB-346: EventKit (the calendar list and the events with their attendees) is read on its own queue, never on the
        // main thread (it asks the calendar daemon and took hundreds of ms with many calendars). The result is applied
        // here; a read that finished after a newer refresh was started is dropped.
        let store = self.store
        let excl = excluded
        Self.eventQueue.async {
            let cals = store.calendars(for: .event).sorted { ($0.source.title, $0.title) < ($1.source.title, $1.title) }
            let use = cals.filter { !excl.contains($0.calendarIdentifier) }
            let now = Date()
            let ek = use.isEmpty ? [] : Self.fetch(store: store, from: now.addingTimeInterval(-3 * 3600), to: now.addingTimeInterval(36 * 3600), calendars: use)
            let result = EventKitRead(calendars: cals, events: ek)
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    guard gen == CalendarService.shared.refreshGeneration else { return }
                    CalendarService.shared.firstReadDone = true
                    CalendarService.shared.calendars = result.calendars
                    CalendarService.shared.events = Self.dedup(Self.merge(ek: result.events, google: GoogleService.shared.events))
                }
            }
        }
    }

    /// PB-346: one serial queue for every EventKit read, so two refreshes never read the store at once.
    nonisolated static let eventQueue = DispatchQueue(label: "pacenote.calendar.eventkit", qos: .utility)
    private var refreshGeneration = 0
    private var firstReadDone = false
    /// What one off-main read hands back (EventKit objects are only read again on the main thread as plain values).
    private struct EventKitRead: @unchecked Sendable { let calendars: [EKCalendar]; let events: [CalEvent] }

    /// 2026-11-17 (owner): Refresh by hand. A meeting added a minute ago may start in a few minutes and needs preparing,
    /// so nobody should have to wait for the automatic refresh (Mac calendars when macOS syncs them, Google accounts
    /// every 5 minutes). macOS is asked to sync its calendar accounts now, the connected Google accounts are read again,
    /// the list is rebuilt, and once more a few seconds later, because macOS finishes its sync after the call returns.
    @Published private(set) var syncing = false
    @Published private(set) var lastSync: Date?

    func syncNow(from place: String) {
        guard !syncing, demo == nil else { return }
        syncing = true
        if access == .granted { store.refreshSourcesIfNecessary() }
        let before = Set(events.map(\.id))
        Task { @MainActor in
            if GoogleService.shared.connected { await GoogleService.shared.refreshEvents() }
            refresh()
            try? await Task.sleep(nanoseconds: 4_000_000_000)
            if access == .granted { store.refreshSourcesIfNecessary() }
            refresh()
            try? await Task.sleep(nanoseconds: 1_000_000_000)      // PB-346: the read runs off the main thread; let it land before the count
            lastSync = Date()
            syncing = false
            UsageLog.log("calendar_refresh", ["from": place, "new": events.filter { !before.contains($0.id) }.count])
        }
    }

    /// rules/google.yaml > calendar.merge: one row per occurrence; the EventKit row stays and takes the Google details.
    nonisolated static func merge(ek: [CalEvent], google: [CalEvent]) -> [CalEvent] {
        guard !google.isEmpty else { return ek }
        let p = CalendarMerge.plan(eventKit: ek.map { ($0.uid, $0.start) }, google: google.map { ($0.uid ?? $0.id, $0.start) })
        var rows = ek
        for (i, g) in p.enrich {
            rows[i].attachments = google[g].attachments
            rows[i].meetCode = google[g].meetCode ?? rows[i].meetCode
            rows[i].calKeys = TeamCalendar.keys(rows[i].calKeys, google[g].calKeys)     // PB-115: its Google calendar too
            if rows[i].link == nil { rows[i].link = google[g].link }
        }
        return (rows + p.keepGoogle.map { google[$0] }).sorted { $0.start < $1.start }
    }

    /// 0.9.6 (owner): the same meeting invited to two connected accounts is one row: the same link and start
    /// (attendees are not compared), or the same UID and start when there is no link. The kept row is the same on
    /// every refresh (macOS calendars before Pacenote's Google rows, then the account name), so its brief and its
    /// hidden state stay; it takes the details the copies have and remembers their ids.
    nonisolated static func dedup(_ rows: [CalEvent]) -> [CalEvent] {
        let r = rows.sorted { ($0.start, $0.fromGoogle ? 1 : 0, $0.account, $0.id) < ($1.start, $1.fromGoogle ? 1 : 0, $1.account, $1.id) }
        return CalendarDedup.groups(link: r.map(\.link), uid: r.map(\.uid), start: r.map(\.start)).map { g in
            var k = r[g[0]]
            k.accounts = [k.account]
            for i in g.dropFirst() {
                let c = r[i]
                if !k.accounts.contains(c.account) { k.accounts.append(c.account) }
                k.copies.append(c.id)
                k.link = k.link ?? c.link
                k.meetCode = k.meetCode ?? c.meetCode
                k.uid = k.uid ?? c.uid
                k.calKeys = TeamCalendar.keys(k.calKeys, c.calKeys)       // PB-115
                k.attachments += c.attachments.filter { !k.attachments.contains($0) }
                k.attendees += c.attendees.filter { !k.attendees.contains($0) }
                k.emails += c.emails.filter { !k.emails.contains($0) }
            }
            return k
        }
    }

    /// Hidden through this row or one of its copies (hidden before the copies were folded).
    func isHidden(_ e: CalEvent) -> Bool { hidden.contains(e.id) || e.copies.contains { hidden.contains($0) } }

    /// 0.8.5: the next event whose title contains a text within `days` (a comparison of preparations, PrepBench).
    func next(titleContains want: String, days: Double = 14) -> CalEvent? {
        guard demo == nil, access == .granted else { return nil }
        let use = calendars.filter { !excluded.contains($0.calendarIdentifier) }
        guard !use.isEmpty else { return nil }
        let now = Date()
        return fetch(from: now, to: now.addingTimeInterval(days * 86400), calendars: use)
            .first { $0.title.lowercased().contains(want.lowercased()) && $0.start > now }
    }

    /// The Day screen: the events of any window in the ticked Mac calendars. `events` (Up next, reminders, the team's
    /// calendar) keeps its own window and is not touched.
    func window(from: Date, to: Date) -> [CalEvent] {
        if let d = demo { return d.filter { $0.start < to && $0.end > from } }
        guard access == .granted else { return [] }
        let use = calendars.filter { !excluded.contains($0.calendarIdentifier) }
        return use.isEmpty ? [] : fetch(from: from, to: to, calendars: use)
    }
    var isDemo: Bool { demo != nil }

    /// PB-384: the phone upload's own read (PhoneCalendar.pastWindow back, aheadWindow ahead: 7 days), apart from `events`,
    /// which Home, Up next, auto start, the tips and the team calendar keep at 36 hours. EventKit is read on `eventQueue`
    /// like refresh(), Google through fetchChecked, with the same filters, merge and dedup, so a row keeps the uid and the
    /// event key it has in `events`. `complete` is false when the first macOS read is not done or a Google calendar did not
    /// answer (or is not listed yet): the caller then keeps what it had.
    func readAhead(from: Date, to: Date) async -> (events: [CalEvent], complete: Bool) {
        if let d = demo { return (d.filter { $0.start >= from && $0.start <= to }, true) }
        let ekReady = access != .granted || firstReadDone
        var ek: [CalEvent] = []
        if access == .granted {
            let store = self.store, excl = excluded
            ek = await withCheckedContinuation { (c: CheckedContinuation<EventKitRead, Never>) in
                Self.eventQueue.async {
                    let use = store.calendars(for: .event).filter { !excl.contains($0.calendarIdentifier) }
                    c.resume(returning: EventKitRead(calendars: [], events: use.isEmpty ? [] : Self.fetch(store: store, from: from, to: to, calendars: use)))
                }
            }.events
        }
        let g = GoogleService.shared
        func isListed() -> Bool { PhoneCalendar.googleListed(loaded: !g.firstLoadPending, accounts: g.calendarAccounts, listed: Set(g.calendars.map(\.account))) }
        var listed = isListed()
        // a calendar list that failed (offline at start) is never read again by the 5-minute timer: ask for it once here,
        // or the phone would keep its old set all session
        if !listed && !g.firstLoadPending && g.connected { await g.refreshCalendars(); listed = isListed() }
        var google: [CalEvent] = [], answered = true
        if g.connected && listed {
            let r = await g.fetchChecked(from: from, to: to)
            google = r.events; answered = r.complete
        }
        let complete = PhoneCalendar.readComplete(eventKitReady: ekReady, googleListed: listed, googleAnswered: answered)
        return (Self.dedup(Self.merge(ek: ek, google: google)), complete)
    }

    /// The synchronous reads that return a value (the Day screen, PrepBench) keep reading here; the poll no longer does.
    private func fetch(from: Date, to: Date, calendars use: [EKCalendar]) -> [CalEvent] {
        Self.fetch(store: store, from: from, to: to, calendars: use)
    }

    nonisolated private static func fetch(store: EKEventStore, from: Date, to: Date, calendars use: [EKCalendar]) -> [CalEvent] {
        let pred = store.predicateForEvents(withStart: from, end: to, calendars: use)
        var out: [CalEvent] = []
        for e in store.events(matching: pred) where !e.isAllDay {
            if let me = e.attendees?.first(where: { $0.isCurrentUser }), me.participantStatus == .declined { continue }
            if e.status == .canceled { continue }
            let key = e.hasRecurrenceRules
                ? "cal:" + (e.calendarItemExternalIdentifier ?? e.calendarItemIdentifier)
                : "title:" + StartCallModel.slugify(e.title ?? "")
            let names = (e.attendees ?? []).filter { !$0.isCurrentUser && $0.participantType != .room && $0.participantType != .resource }
                .compactMap { a -> String? in
                    if let n = a.name, !n.isEmpty, !n.contains("@") { return n }
                    // 2026-10-28: an attendee without a display name: "o.starodubtseva@..." -> "O. Starodubtseva".
                    let local = a.url.absoluteString.replacingOccurrences(of: "mailto:", with: "").components(separatedBy: "@").first ?? ""
                    let parts = local.split(whereSeparator: { ".-_".contains($0) }).map { $0.prefix(1).uppercased() + $0.dropFirst() }
                    return parts.isEmpty ? nil : parts.enumerated().map { $0.offset < parts.count - 1 && $0.element.count == 1 ? $0.element + "." : $0.element }.joined(separator: " ")
                }
            let emails = (e.attendees ?? []).filter { !$0.isCurrentUser && $0.participantType != .room && $0.participantType != .resource }
                .map { $0.url.absoluteString.replacingOccurrences(of: "mailto:", with: "").lowercased() }.filter { $0.contains("@") }
            let text = [e.url?.absoluteString, e.location, e.notes].compactMap { $0 }.joined(separator: " ")
            // PB-145: the id format a host app derives too (PacenoteCalls), so both apps lock the same meeting
            var ce = CalEvent(id: MeetingCallLock.calendarEventID(eventIdentifier: e.eventIdentifier ?? e.calendarItemIdentifier, start: e.startDate),
                              seriesKey: key, title: (e.title ?? "").isEmpty ? L("cal.untitled") : e.title!,
                              start: e.startDate, end: e.endDate, calendar: e.calendar.title, account: e.calendar.source.title,
                              color: e.calendar.color ?? .systemBlue, attendees: names, link: Self.meetingLink(in: text),
                              recurring: e.hasRecurrenceRules, emails: emails)
            ce.uid = e.calendarItemExternalIdentifier
            ce.calKeys = [TeamCalendar.macKey(e.calendar.calendarIdentifier)]     // PB-115
            ce.meetCode = ce.link.flatMap(GoogleEvent.meetCode)
            out.append(ce)
        }
        return out.sorted { $0.start < $1.start }
    }

    nonisolated static func meetingLink(in text: String) -> String? {
        let pat = "https://[A-Za-z0-9.-]*(meet\\.google\\.com|zoom\\.us|teams\\.microsoft\\.com|teams\\.live\\.com)/[^\\s<>\"]+"
        guard let r = text.range(of: pat, options: .regularExpression) else { return nil }
        return String(text[r])
    }

    /// The Meet code of a past call from the calendars of its day (`events` holds only the last 3 h).
    func meetCode(title: String, start: Date, end: Date) async -> String? {
        let from = start.addingTimeInterval(-1800), to = start.addingTimeInterval(1800)
        let use = calendars.filter { !excluded.contains($0.calendarIdentifier) }
        var ek: [CalEvent] = []
        if access == .granted && !use.isEmpty {      // PB-346: off the main thread, like refresh()
            let store = self.store
            ek = await withCheckedContinuation { (c: CheckedContinuation<EventKitRead, Never>) in
                Self.eventQueue.async { c.resume(returning: EventKitRead(calendars: [], events: Self.fetch(store: store, from: from, to: to, calendars: use))) }
            }.events
        }
        let all = Self.dedup(Self.merge(ek: ek, google: await GoogleService.shared.fetch(from: from, to: to)))
        return MeetPick.code(all.map { MeetPick.Event(title: $0.title, start: $0.start, end: $0.end, code: $0.meetCode) }, title: title, start: start, end: end)
    }

    func event(_ id: String) -> CalEvent? { events.first { $0.id == id } ?? events.first { $0.copies.contains(id) } }

    static func openInternetAccounts() {
        for s in ["x-apple.systempreferences:com.apple.Internet-Accounts-Settings.extension", "x-apple.systempreferences:com.apple.preferences.internetaccounts"] {
            if let u = URL(string: s), NSWorkspace.shared.open(u) { return }
        }
    }

    /// The calls to choose from now: in progress, just ended (15 min) or starting in the next 3 h.
    /// Several at the same time are normal (owner): the PM picks the one he is actually going to.
    func aroundNow(_ now: Date = ShotDemo.now) -> [CalEvent] {
        events.filter { !isHidden($0) && $0.end > now.addingTimeInterval(-15 * 60) && $0.start < now.addingTimeInterval(3 * 3600) }
    }

    func upcoming(_ now: Date = ShotDemo.now) -> [CalEvent] {
        events.filter { !isHidden($0) && $0.end > now }
    }

    // MARK: optional reminder (Settings > General > Calendars)

    private func askNotifications() {
        UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound]) { _, _ in }
    }

    private func checkReminders() {
        guard remind, access == .granted else { return }
        let now = Date()
        for e in upcoming(now) where !reminded.contains(e.id) {
            let mins = e.start.timeIntervalSince(now) / 60
            guard mins > 0, mins <= Double(remindMinutes) else { continue }
            reminded.insert(e.id)
            let c = UNMutableNotificationContent()
            c.title = e.title
            c.body = L("notification.callSoon", ["time": DateFormatter.localizedString(from: e.start, dateStyle: .none, timeStyle: .short)])
            UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: "lt-" + e.id, content: c, trigger: nil))
        }
    }
}

/// 2026-10-27 (owner): Settings > Calendars, everything about calendars in one place. Nothing to install:
/// macOS signs in to Google and Microsoft (Internet Accounts) and Live Tips reads the calendars through EventKit.
struct CalendarsPane: View {
    @ObservedObject var cal = CalendarService.shared
    @State private var accountsOpen = false
    @State private var remembered = SeriesMemory.shared.count
    @AppStorage(AutoStart.defaultsKey) private var autoSuggest = true
    @AppStorage(MeetingEndWatch.defaultsKey) private var meetEndStop = true
    @AppStorage(MeetingLauncher.enabledKey) private var openMeeting = true
    @State private var launches = MeetingLauncher.shared.rememberedCount
    @ObservedObject private var acct = PacenoteAccount.shared       // the switch and the ticks are per account
    @State private var teamShareRev = 0                             // redraws after the switch is set

    var body: some View {
        Form {
            Section {
                // Pacenote 0.8 (F4, spec 8): folded once the accounts are there.
                let hasAccounts = !cal.calendars.isEmpty
                DisclosureGroup(isExpanded: Binding(get: { !hasAccounts || accountsOpen }, set: { accountsOpen = $0 })) {
                VStack(alignment: .leading, spacing: 6) {
                    Text(L("cal.addEachGoogleOr"))
                    Text(L("cal.googleAddAccountGoogle"))
                        .font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
                }
                HStack {
                    let accounts = Set(cal.calendars.map { $0.source.title }).sorted()
                    Text(accounts.isEmpty ? L("cal.noAccounts") : accounts.joined(separator: ", ")).foregroundStyle(PN.C.text3).lineLimit(2)
                    Spacer()
                    Button(L("cal.openInternetAccounts")) { CalendarService.openInternetAccounts() }
                }
                } label: { Text(Set(cal.calendars.map { $0.source.title }).sorted().joined(separator: ", ")).foregroundStyle(PN.C.text3).lineLimit(1) }
            } header: { DaySetHead(L("cal.1YourAccounts"), note: L("settings.calendars.note") + " " + L("settings.calendars.blocked")) } footer: { DaySetFoot(L("settings.calendars.note") + " " + L("settings.calendars.blocked"), fixed: false) }
            Section {
                HStack {
                    Image(systemName: cal.access == .granted ? "checkmark.circle.fill" : "circle").foregroundStyle(cal.access == .granted ? PN.C.turn : PN.C.text3)
                    Text(cal.access == .granted ? L("settings.calendars.granted") : cal.access == .denied ? L(CalendarEmpty.textKey(cal.emptyCause ?? cal.accessCause)) : "Not connected yet")
                    Spacer()
                    if cal.access != .granted { Button(cal.access == .denied ? L("cal.openPrivacy") : L("cal.connect")) { cal.connect() } }
                    else { Button(L("cal.refresh")) { cal.refresh() } }
                }
            } header: { DaySetHead(L("cal.2Access")) }
            // PB-115 (SX1, owner 25.11): the master switch is on by default; each calendar is off until ticked. Outside
            // the macOS access block: a Google account in Pacenote is enough.
            // review r9: the switch belongs to the signed-in account, so another account's "on" never undoes this one's "off"
            let signedOut = TeamCalendarSync.me.isEmpty
            let teamShare = teamShareRev >= 0 && TeamCalendarSync.enabled
            Section {
                Toggle(L("teamcal.share"), isOn: Binding(get: { teamShare },
                                                         set: { TeamCalendarSync.enabled = $0; teamShareRev += 1 }))
                    .disabled(signedOut)
                TeamCalendarList().disabled(!teamShare || signedOut)     // ticks are kept per account
            } header: { DaySetHead(L("teamcal.section")) } footer: {
                Text(L("teamcal.footer")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
            }
            // PB-29 (P1, owner 15.12): the person's own upcoming events for the phone web app; off until turned on
            let phoneShare = teamShareRev >= 0 && PhoneCalendarSync.enabled
            Section {
                Toggle(L("phonecal.share"), isOn: Binding(get: { phoneShare },
                                                          set: { PhoneCalendarSync.enabled = $0; teamShareRev += 1 }))
                    .disabled(signedOut)
                PhoneCalendarList().disabled(!phoneShare || signedOut)
            } header: { DaySetHead(L("phonecal.section")) } footer: {
                Text(L("phonecal.footer")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
            }
            if cal.access == .granted {
                Section {
                    if cal.calendars.isEmpty {
                        Text(L("cal.noCalendarsYetAdd")).foregroundStyle(PN.C.text3)
                    }
                    CalendarList()
                } header: { DaySetHead(L("cal.3CalendarsWithYour"), note: L("cal.onlyTheTickedCalendars")) } footer: { DaySetFoot(L("cal.onlyTheTickedCalendars"), fixed: false) }
                Section {
                    // Pacenote 0.8 (idea 08): a quiet offer to start tips when a meeting app is on at a calendar call.
                    Toggle(L("auto.setting"), isOn: $autoSuggest).help(L("auto.settingHelp"))
                    Toggle(L("meetend.setting"), isOn: $meetEndStop).help(L("meetend.settingHelp"))   // 2026-11-10 (owner)
                    // 0.9.6 (owner): Start call also opens the meeting (MeetingLauncher)
                    Toggle(L("launch.setting"), isOn: $openMeeting).help(L("launch.settingHelp"))
                    HStack {
                        Text(L("launch.remembered", ["n": "\(launches)"]))
                        Spacer()
                        Button(L("cal.forgetAll")) { MeetingLauncher.shared.forgetAll(); launches = 0 }.disabled(launches == 0)
                    }
                    Toggle(L("cal.remindMeBeforeCalendar"), isOn: $cal.remind)
                    if cal.remind { Stepper(L("cal.minBefore", ["n": "\(cal.remindMinutes)"]), value: $cal.remindMinutes, in: 1...15) }
                    HStack {
                        Text(cal.hidden.isEmpty ? L("cal.noHidden") : L("cal.hiddenN", ["n": "\(cal.hidden.count)"]))
                        Spacer()
                        Button(L("cal.showThemAgain")) { cal.hidden = [] }.disabled(cal.hidden.isEmpty)
                    }
                    HStack {
                        Text(L("cal.remembered", ["n": "\(remembered)"]))
                        Spacer()
                        Button(L("cal.forgetAll")) { SeriesMemory.shared.forgetAll(); remembered = 0 }.disabled(remembered == 0)
                    }
                } header: { DaySetHead(L("set.behaviour"), note: L("cal.theReminderIsOff")) } footer: { DaySetFoot(L("cal.theReminderIsOff"), fixed: false) }
            }
        }
        .formStyle(.grouped).toggleStyle(.pnSwitch)
        .onAppear { cal.refresh(); remembered = SeriesMemory.shared.count }
    }
}

/// The calendars grouped by account, with All and None per account. Shared by Settings > Calendars and Home.
struct CalendarList: View {
    @ObservedObject var cal = CalendarService.shared

    var body: some View {
        let groups = Dictionary(grouping: cal.calendars, by: { $0.source.title })
        ForEach(groups.keys.sorted(), id: \.self) { acc in
            VStack(alignment: .leading, spacing: 4) {
                HStack {
                    Text(acc).font(PN.Font.caption.weight(.semibold)).foregroundStyle(PN.C.text3)
                    Spacer()
                    Button(L("cal.all")) { for c in groups[acc] ?? [] { cal.excluded.remove(c.calendarIdentifier) } }.buttonStyle(.pnTertiary).font(PN.Font.caption)
                    Button(L("cal.none")) { for c in groups[acc] ?? [] { cal.excluded.insert(c.calendarIdentifier) } }.buttonStyle(.pnTertiary).font(PN.Font.caption)
                }
                ForEach(groups[acc] ?? [], id: \.calendarIdentifier) { c in
                    Toggle(isOn: Binding(get: { !cal.excluded.contains(c.calendarIdentifier) },
                                         set: { on in if on { cal.excluded.remove(c.calendarIdentifier) } else { cal.excluded.insert(c.calendarIdentifier) } })) {
                        HStack(spacing: 6) {
                            Circle().fill(Color(nsColor: c.color ?? .systemBlue)).frame(width: 8, height: 8)
                            Text(c.title).lineLimit(1)
                        }
                    }
                    .toggleStyle(.pnCheckbox)
                }
            }
        }
    }
}

/// PB-115 (owner 25.11): every macOS calendar and every Google calendar connected in Pacenote, each with its own
/// "Show to my team lead" box. Off until ticked; a calendar that shows up later starts off too.
struct TeamCalendarList: View {
    @ObservedObject var cal = CalendarService.shared
    @ObservedObject var google = GoogleService.shared
    @ObservedObject private var acct = PacenoteAccount.shared       // another account: its own ticks are shown
    @State private var rev = 0                                      // redraw after a tick (the ticks live in UserDefaults)
    /// Read at every draw, never a copy from when Settings opened.
    private var current: Set<String> { _ = rev; return TeamCalendarSync.ticked }

    var body: some View {
        let ticked = current
        let mac = Dictionary(grouping: cal.calendars, by: { $0.source.title })
        let goo = Dictionary(grouping: google.calendars, by: { $0.account })
        VStack(alignment: .leading, spacing: 10) {
            Text(L("teamcal.show")).font(PN.Font.caption.weight(.semibold)).foregroundStyle(PN.C.text2)
            if mac.isEmpty && goo.isEmpty {
                Text(L("teamcal.noCalendars")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
            }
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
                    var t = TeamCalendarSync.ticked                 // the signed-in account's set as stored now
                    if on { t.insert(r.key) } else { t.remove(r.key) }
                    TeamCalendarSync.ticked = t; rev += 1
                })) {
                    HStack(spacing: 6) {
                        Circle().fill(r.color).frame(width: 8, height: 8)
                        Text(r.title).lineLimit(1)
                    }
                }
                .toggleStyle(.pnCheckbox)
                .accessibilityLabel(L("teamcal.showOne", ["calendar": r.title]))
            }
        }
    }
}

/// The same list as a popover in Home.
struct CalendarPicker: View {
    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(L("cal.calendarsWithYourCalls")).font(PN.sys(.headline, 13, .semibold))
            Text(L("cal.onlyTheTickedOnes")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
            ScrollView { VStack(alignment: .leading, spacing: 10) { CalendarList() } }
            Button(L("cal.moreInSettingsCalendars")) { SettingsWindow.show(tab: "calendars") }.buttonStyle(.pnTertiary).font(PN.Font.caption)
        }
        .padding(14)
        .frame(width: 340, height: 400)
    }
}


/// 2026-11-17 (owner): the Refresh calendars button (Home > Coming up, the menu bar panel). A spinner while it works;
/// the tooltip says when it last refreshed by hand.
struct CalendarRefreshButton: View {
    @ObservedObject private var cal = CalendarService.shared
    let place: String
    var shortcut = false

    var body: some View {
        let b = Button { cal.syncNow(from: place) } label: {
            if cal.syncing { PNSpinner(size: 16).frame(width: 14, height: 14) }
            else { Image(systemName: "arrow.clockwise").foregroundStyle(PN.C.text2) }
        }
        .buttonStyle(.borderless).disabled(cal.syncing)
        .help(help).accessibilityLabel(L("cal.refreshNow"))
        if shortcut { b.keyboardShortcut("r", modifiers: .command) } else { b }
    }

    private var help: String {
        var t = L("cal.refreshNow.help") + (shortcut ? " ⌘R" : "")
        if let d = cal.lastSync {
            let f = DateFormatter(); f.dateFormat = "HH:mm"
            t += "\n" + L("cal.refreshNow.last", ["t": f.string(from: d)])
        }
        return t
    }
}
