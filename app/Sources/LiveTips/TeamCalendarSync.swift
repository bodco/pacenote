import AppKit
import Combine
import LiveTipsCore
import SwiftUI

/// PB-115 (SX1, owner 25.11): sends the events of the calendars the person ticked to the Pacenote server for the team
/// lead, and loads the team's calendar and calls for a lead's Home. Rules and the payload: LiveTipsCore/TeamCalendar.swift.
///
/// Sending: only while signed in, with exactly one team organization where someone sees my calls, never in demo or
/// screenshot mode, and only when a calendar is ticked or the server still holds a set from here (TeamCalendar.plan):
/// with nothing ticked no request is made at all, whatever the notice, the timer or Settings did. The whole shared set
/// replaces what the server had, and only when it changed (or every 6 hours), checked a minute after the calendar
/// changes and every 5 minutes; a change in Settings goes at that next sync, and switching off or unticking everything
/// sends an empty set once, which removes the shared events from the lead's view.
@MainActor
final class TeamCalendarSync {
    static let shared = TeamCalendarSync()

    private var started = false
    private var timer: Timer?
    private var eventsSub: AnyCancellable?
    private var running = false
    private var inflight: Task<Void, Never>?
    private var signingOutAt: Date?         // review r3: no sync goes while (or just after) this account signs out
    private var hold: TeamCalendar.Hold?    // review r5: a refused request waits (TeamCalendar.hold), per account

    /// The master switch of the signed-in account (review r9: per account, like the ticks). Setting it syncs a few seconds later.
    static var enabled: Bool {
        get { TeamCalendar.enabled(UserDefaults.standard.object(forKey: TeamCalendar.enabledKey), me: me) }
        set {
            let d = TeamCalendar.storingEnabled(newValue, me: me, into: UserDefaults.standard.object(forKey: TeamCalendar.enabledKey))
            UserDefaults.standard.set(d, forKey: TeamCalendar.enabledKey); shared.soon()
        }
    }
    /// The signed-in account's email: ticks and the notice are kept per account (TeamCalendar.ticked).
    static var me: String { PacenoteAccount.shared.session?.email ?? "" }
    /// The calendars this account ticked (Settings > Integrations > Calendars > Team). Setting it syncs a few seconds later.
    static var ticked: Set<String> {
        get { TeamCalendar.ticked(UserDefaults.standard.object(forKey: TeamCalendar.calendarsKey), me: me) }
        set {
            let d = TeamCalendar.storing(newValue, me: me, into: UserDefaults.standard.object(forKey: TeamCalendar.calendarsKey))
            UserDefaults.standard.set(d, forKey: TeamCalendar.calendarsKey); shared.soon()
        }
    }
    /// The Home line was answered. Uploads nothing by itself: no calendar is ticked until the person ticks it.
    static func markNoticeSeen() { UserDefaults.standard.set(me, forKey: TeamCalendar.noticeKey) }
    static var noticeSeen: Bool { TeamCalendar.noticeSeen(UserDefaults.standard.object(forKey: TeamCalendar.noticeKey), me: me) }

    private static var demo: Bool { SheetShots.active || ProcessInfo.processInfo.environment["LT_SUPPORT_DIR"] != nil }

    func start() {
        guard !started, !Self.demo else { return }
        started = true
        eventsSub = CalendarService.shared.$events.dropFirst().debounce(for: .seconds(60), scheduler: DispatchQueue.main)
            .sink { _ in MainActor.assumeIsolated { TeamCalendarSync.shared.sync() } }
        timer = Timer.scheduledTimer(withTimeInterval: 300, repeats: true) { _ in let span = ActionTrail.span(UITimerPolicy.tickName("team_calendar")); defer { span.end() }
            MainActor.assumeIsolated { TeamCalendarSync.shared.sync() }
        }
        NotificationCenter.default.addObserver(forName: PacenoteAccount.orgsChanged, object: nil, queue: .main) { _ in
            MainActor.assumeIsolated { TeamCalendarSync.shared.soon() }
        }
    }

    /// The next sync, a few seconds from now (a change in Settings, the notice, organizations changed).
    func soon() {
        guard started else { return }
        DispatchQueue.main.asyncAfter(deadline: .now() + 5) { MainActor.assumeIsolated { TeamCalendarSync.shared.sync() } }
    }

    /// Before signing out: the set the server holds from this account is emptied, so the lead stops seeing it. Best
    /// effort: when it does not get through, it stays until those events end (at most 36 hours). Never in demo mode.
    /// Also before the launch sync started (review r3); a PUT already on its way is awaited first and no new one starts
    /// for a minute, so no older set lands after the empty one.
    func signingOut() async {
        guard !Self.demo else { return }
        signingOutAt = Date()
        await inflight?.value
        let acct = PacenoteAccount.shared
        let key = TeamCalendar.sentKey(acct.session?.email ?? "")
        guard acct.signedIn, let last = TeamCalendar.Sent.read(UserDefaults.standard.string(forKey: key)) else { return }
        guard let r = try? await acct.api("PUT", TeamCalendar.sharePath, body: TeamCalendar.body([], org: last.org)) else { return }
        if TeamCalendar.cleared(r.1, body: r.0) { UserDefaults.standard.removeObject(forKey: key) }
        signingOutAt = Date()                   // the hold covers the logout call that follows
    }

    /// The rows of the calendar as the rules see them.
    static func sources(_ cal: CalendarService) -> [TeamCalendar.Source] {
        cal.events.map {
            TeamCalendar.Source(title: $0.title, start: $0.start, end: $0.end, attendees: $0.attendees.count, link: $0.link,
                                calendars: $0.calKeys, hidden: cal.isHidden($0))
        }
    }

    func sync() {
        let acct = PacenoteAccount.shared
        guard started, !running, acct.signedIn, let me = acct.me else { return }
        if !TeamCalendar.maySync(signingOutAt: signingOutAt, now: Date()) { return }
        let org = TeamCalendar.leadOrg(me.orgs)
        let rows = TeamCalendar.select(Self.sources(.shared), on: Self.enabled, ticked: Self.ticked)
        let body = TeamCalendar.body(rows, org: org ?? "")
        let h = TeamCalendar.hash(body)
        let key = TeamCalendar.sentKey(acct.session?.email ?? "")
        let last = TeamCalendar.Sent.read(UserDefaults.standard.string(forKey: key))
        let now = Date().timeIntervalSince1970
        let put: (body: Data, after: TeamCalendar.Sent?, clear: Bool)      // what the server holds after a 2xx (nil: nothing)
        switch TeamCalendar.plan(rows: rows.count, hash: h, org: org, last: last, now: now) {
        case .none: return
        case .clear(let o): put = (TeamCalendar.body([], org: o), nil, true)
        case .send(let o, let empty): put = (body, empty ? nil : TeamCalendar.Sent(hash: h, at: now, org: o), false)
        }
        let who = acct.session?.email ?? "", putHash = TeamCalendar.hash(put.body)
        if TeamCalendar.held(hold, account: who, hash: putHash, now: now) { return }
        running = true
        inflight = Task { @MainActor in
            defer { running = false; inflight = nil }
            guard let r = try? await acct.api("PUT", TeamCalendar.sharePath, body: put.body) else { return }   // no network: next time
            if put.clear {
                // the old organization: gone or refused for good is as good as emptied; then the new one goes
                if TeamCalendar.cleared(r.1, body: r.0) { UserDefaults.standard.removeObject(forKey: key); soon() }
                else { AppLog.app("team calendar: clear \(r.1)") }
            } else if (200..<300).contains(r.1) {
                hold = nil
                if let s = put.after { UserDefaults.standard.set(s.stored, forKey: key) } else { UserDefaults.standard.removeObject(forKey: key) }
            } else {
                // an older server (no error) or a refusal for good: not again every 5 minutes
                hold = TeamCalendar.hold(after: r.1, body: r.0, account: who, hash: putHash, now: Date().timeIntervalSince1970)
                if !TeamCalendar.notThereYet(r.1) { AppLog.app("team calendar: server \(r.1)") }
            }
        }
    }
}

/// The lead's Home: the team's recent calls and shared calendar, in memory only (D47.9), cleared when the organizations
/// change, on sign-out and when another account signs in (TeamCalendar.listsBelong). Loaded when Home shows Team or All, and every 5 minutes while it does.
@MainActor
final class HomeTeamStore: ObservableObject {
    static let shared = HomeTeamStore()

    struct Call: Identifiable, Equatable { var orgID: String; var item: TeamCalls.Item; var id: String { orgID + "|" + item.id } }

    @Published private(set) var calls: [Call] = []
    @Published private(set) var shared: [TeamCalendar.Shared] = []
    @Published private(set) var loading = false
    @Published private(set) var loadFailed = false   // the last load did not get through: an empty list is not "nothing shared"
    private var loadedAt: Date?
    @Published private(set) var loadedFor: String?   // the account (email) the lists on screen belong to; nil: not loaded yet
    private var lastTry: Date?              // review r7: when a load last started (nil after a clear: load at once)
    private var generation = 0              // review r9: bumped by every clear, so a load that ran across one is dropped

    /// The lists on screen were loaded for the signed-in account (else Team calendar says Loading, not "shared nothing").
    var loaded: Bool { TeamCalendar.listsBelong(loadedFor: loadedFor, me: TeamCalendarSync.me) }

    /// Home's 2-second clock while it shows Team or All: a load 5 minutes after the last try, or at once after a clear.
    func refreshIfDue(_ now: Date) {
        guard PacenoteAccount.shared.signedIn, !loading, TeamCalendar.refreshDue(lastTry: lastTry, now: now) else { return }
        Task { await load(force: true) }
    }

    private init() {
        // signing out, or another account signing in, must not show the previous lead's team (review r2 blocker 2)
        for n in [PacenoteAccount.orgsChanged, PacenoteAccount.sessionChanged] {
            NotificationCenter.default.addObserver(forName: n, object: nil, queue: .main) { _ in
                MainActor.assumeIsolated { HomeTeamStore.shared.clear() }
            }
        }
    }

    func clear() { calls = []; shared = []; loadedAt = nil; loadedFor = nil; loadFailed = false; lastTry = nil; generation += 1 }

    func load(force: Bool = false) async {
        let who = TeamCalendarSync.me
        if !TeamCalendar.listsBelong(loadedFor: loadedFor, me: who) && (!calls.isEmpty || !shared.isEmpty || loadedAt != nil) { clear() }
        guard !loading, PacenoteAccount.shared.signedIn else { if !PacenoteAccount.shared.signedIn { clear() }; return }
        if !force, let t = loadedAt, Date().timeIntervalSince(t) < 120 { return }
        loading = true; defer { loading = false }
        let gen = generation
        let now = Date()
        lastTry = now
        let myID = PacenoteAccount.shared.me?.userID ?? ""
        var cs: [Call] = [], sh: [TeamCalendar.Shared] = []
        var failed = false          // one request failed: keep what is on screen, try again at the next load
        var callsFailed = false     // the calls did not load (the old calls stay on screen)
        var calFailed = false       // the shared calendar itself did not load (the empty Team calendar says so)
        for o in TeamStore.orgs {
            let f = TeamCalls.Filter(from: now.addingTimeInterval(-14 * 86400), to: now)
            let r1 = try? await PacenoteAccount.shared.api("GET", TeamCalls.listPath(org: o.id, filter: f, limit: 10))
            if let r = r1, r.1 == 200, let p = TeamCalls.page(r.0) {
                // the lead's own calls are already under My calls
                cs += p.items.filter { !TeamCalendar.isMine($0.ownerID, me: myID) }.map { Call(orgID: o.id, item: $0) }
            } else { failed = true; callsFailed = true; AppLog.app("team home: calls \(r1.map { String($0.1) } ?? "no network")") }
            let path = TeamCalendar.teamPath(org: o.id, from: now.addingTimeInterval(-3 * 3600), to: now.addingTimeInterval(36 * 3600))
            let r2 = try? await PacenoteAccount.shared.api("GET", path)
            if let r = r2, r.1 == 200, let s = TeamCalendar.shared(r.0, org: o.id) {
                sh += s
            } else if let r = r2, TeamCalendar.notThereYet(r.1) {
                // an older server without the team calendar: nothing shared, not an error
            } else { failed = true; calFailed = true; AppLog.app("team home: calendar \(r2.map { String($0.1) } ?? "no network")") }
        }
        guard gen == generation, TeamCalendar.listsBelong(loadedFor: who, me: TeamCalendarSync.me) else {
            // the account or the organizations changed while this loaded: the answers are stale, drop them and load again
            clear()
            if !TeamCalendarSync.me.isEmpty { Task { @MainActor in await HomeTeamStore.shared.load(force: true) } }
            return
        }
        loadFailed = calFailed
        if failed && (!calls.isEmpty || !shared.isEmpty) {
            // keep what did not load (only ended events go); a part that did load replaces the old one (review r9)
            shared = calFailed ? shared.filter { $0.end > now } : TeamCalendar.teamShared(sh, me: myID, now: now)
            if !callsFailed { calls = cs }
            return
        }
        calls = cs
        shared = TeamCalendar.teamShared(sh, me: myID, now: now)          // the lead's own events are not Team (review r5)
        loadedFor = who
        if !failed { loadedAt = now }                                    // a failed load is tried again at once next time
    }
}

/// The Home line that tells a person in a team once that they can show calendars to their team lead, and leads to the
/// list. Neither button uploads anything: OK only hides it, Choose calendars hides it and opens the list; only a
/// calendar the person ticks is shared (TeamCalendar.plan).
struct TeamCalendarHomeLine: View {
    @ObservedObject private var acct = PacenoteAccount.shared
    @AppStorage(TeamCalendar.noticeKey) private var seenBy = ""      // redraws when answered

    static func shows(_ acct: PacenoteAccount) -> Bool {
        acct.signedIn && !TeamCalendarSync.noticeSeen && TeamCalendar.leadOrg(acct.me?.orgs ?? []) != nil
    }

    var body: some View {
        if !TeamCalendar.noticeSeen(seenBy, me: TeamCalendarSync.me) && Self.shows(acct) {
            HomeBanner(icon: "◷", title: L("teamcal.home.title"),
                       sub: TeamCalendarSync.enabled ? L("teamcal.home.sub") : L("teamcal.home.subOff"),
                       edge: PN.C.text3, iconFill: PN.C.text, iconInk: PN.C.bg,
                       later: (L("teamcal.home.ok"), { TeamCalendarSync.markNoticeSeen() }), go: L("teamcal.home.settings")) {
                TeamCalendarSync.markNoticeSeen()
                SettingsWindow.show(tab: "calendars")
            }
        }
    }
}

/// A teammate's call in Home > Recent calls: whose it is, then the same colleague's call page as the Team tab (B9).
struct HomeTeamCallRow: View {
    let c: HomeTeamStore.Call
    @Environment(\.pnTheme) private var t

    var body: some View {
        let i = c.item
        let sub = [i.ownerName.isEmpty ? L("team.someone") : i.ownerName, i.projectName,
                   i.durationS > 0 ? TeamCalls.length(i.durationS) : ""].filter { !$0.isEmpty }.joined(separator: " · ")
        Button {
            AnalyticsTracker.shared.action("open_team_call", scr: "home", o: c.orgID)
            HomeNav.shared.open(.teamCall(c.orgID, i.id, "summary"))
        } label: {
            HStack(alignment: .firstTextBaseline, spacing: 10) {
                Text(i.start.map(HomeRecentRow.day) ?? "").font(t.homeMono(12)).foregroundStyle(PN.C.text3).frame(width: 86, alignment: .leading)
                VStack(alignment: .leading, spacing: 1) {
                    Text(TeamCalls.title(i, privateLabel: L("team.private"), untitled: L("team.untitled")))
                        .font(t.homeText(16, .semibold)).foregroundStyle(PN.C.text).lineLimit(1)
                    Text(sub).font(t.homeText(13)).foregroundStyle(PN.C.text2).lineLimit(1)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                HomeTagView(kind: .neutral, text: L("teamcal.tag.team"))
            }
            .padding(.vertical, 10)
            .overlay(alignment: .top) { Rectangle().fill(PN.C.rule).frame(height: 1) }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .help(L("teamcal.row.help"))
    }
}

/// The team's shared calendar on a lead's Home: when, whose, the title, how many people and Join. A shared event has no
/// call page until it becomes a call (the server keeps only these four things of it).
struct HomeTeamCalendar: View {
    let rows: [TeamCalendar.Shared]
    var failed = false
    var loaded = true
    @Environment(\.pnTheme) private var t

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text(L("teamcal.home.section")).pnSection().foregroundStyle(PN.C.text).accessibilityAddTraits(.isHeader).padding(.bottom, 8)
            if let note = TeamCalendar.emptyNote(rows: rows.count, loaded: loaded, failed: failed) {
                Text(L(note)).font(t.homeText(14)).foregroundStyle(PN.C.text3).padding(.vertical, 10)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .overlay(alignment: .top) { Rectangle().fill(PN.C.rule).frame(height: 1) }
            }
            ForEach(Array(rows.prefix(8).enumerated()), id: \.offset) { _, r in row(r) }    // two events can share an id
        }
    }

    private func row(_ r: TeamCalendar.Shared) -> some View {
        let f = DateFormatter(); f.locale = Locale(identifier: L10n.lang == "uk" ? "uk_UA" : "en_US")
        f.dateFormat = ShotDemo.isToday(r.start) ? "HH:mm" : "EEE HH:mm"
        let who = r.ownerName.isEmpty ? L("team.someone") : r.ownerName
        let people = r.attendees > 0 ? L(TeamCalendar.peopleKey(r.attendees), ["n": "\(r.attendees)"]) : ""
        return HStack(alignment: .firstTextBaseline, spacing: 10) {
            Text(f.string(from: r.start)).font(t.homeMono(12)).foregroundStyle(PN.C.text3).frame(width: 86, alignment: .leading)
            VStack(alignment: .leading, spacing: 1) {
                Text(r.title.isEmpty ? L("team.untitled") : r.title).font(t.homeText(16, .semibold)).foregroundStyle(PN.C.text).lineLimit(1)
                Text([who, people].filter { !$0.isEmpty }.joined(separator: " · ")).font(t.homeText(13)).foregroundStyle(PN.C.text2).lineLimit(1)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            if let u = r.link { HomeLink(L("teamcal.join"), size: 13) { NSWorkspace.shared.open(u) } }
        }
        .padding(.vertical, 10)
        .overlay(alignment: .top) { Rectangle().fill(PN.C.rule).frame(height: 1) }
    }
}
