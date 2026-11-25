import AppKit
import Combine
import LiveTipsCore
import SwiftUI

/// PB-115 (SX1, D58): sends the shared part of this Mac's calendar to the Pacenote server for the team lead, and loads
/// the team's calendar and calls for a lead's Home. Rules and the payload: LiveTipsCore/TeamCalendar.swift.
///
/// Sending: only while signed in, with someone who sees my calls in a team organization, after the person was told once
/// (onboarding or the Home line), never in demo or screenshot mode. The whole shared set replaces what the server had,
/// and only when it changed (or every 6 hours), checked a minute after the calendar changes and every 5 minutes; a
/// change in Settings goes at that next sync, and switching off sends an empty set, which removes the shared events
/// from the lead's view.
@MainActor
final class TeamCalendarSync {
    static let shared = TeamCalendarSync()

    private var started = false
    private var timer: Timer?
    private var eventsSub: AnyCancellable?
    private var running = false
    private var notThereUntil: Date?

    static var enabled: Bool { TeamCalendar.enabled(UserDefaults.standard.object(forKey: TeamCalendar.enabledKey)) }
    static var scope: TeamCalendar.Scope { TeamCalendar.scope(UserDefaults.standard.object(forKey: TeamCalendar.scopeKey)) }
    static var noticeSeen: Bool { UserDefaults.standard.bool(forKey: TeamCalendar.noticeKey) }
    static func markNoticeSeen() { UserDefaults.standard.set(true, forKey: TeamCalendar.noticeKey); shared.soon() }

    private static var demo: Bool { SheetShots.active || ProcessInfo.processInfo.environment["LT_SUPPORT_DIR"] != nil }

    func start() {
        guard !started, !Self.demo else { return }
        started = true
        eventsSub = CalendarService.shared.$events.dropFirst().debounce(for: .seconds(60), scheduler: DispatchQueue.main)
            .sink { _ in MainActor.assumeIsolated { TeamCalendarSync.shared.sync() } }
        timer = Timer.scheduledTimer(withTimeInterval: 300, repeats: true) { _ in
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

    /// The rows of the calendar as the rules see them.
    static func sources(_ cal: CalendarService) -> [TeamCalendar.Source] {
        cal.events.map {
            TeamCalendar.Source(title: $0.title, start: $0.start, end: $0.end, attendees: $0.attendees.count, link: $0.link,
                                privacy: $0.privacy, hidden: cal.isHidden($0))
        }
    }

    private func sentKey(_ who: String) -> String { "teamCalSent." + who }

    func sync() {
        let acct = PacenoteAccount.shared
        guard started, !running, acct.signedIn, Self.noticeSeen, let me = acct.me, TeamCalendar.hasLead(me.orgs) else { return }
        if let u = notThereUntil, u > Date() { return }
        let rows = TeamCalendar.select(Self.sources(.shared), on: Self.enabled, scope: Self.scope)
        let body = TeamCalendar.body(rows)
        let h = TeamCalendar.hash(body)
        let key = sentKey(acct.session?.email ?? "")
        let last = UserDefaults.standard.string(forKey: key) ?? ""
        let parts = last.split(separator: "|")
        let at = parts.count == 2 ? Double(parts[1]) ?? 0 : 0
        guard parts.first.map(String.init) != h || Date().timeIntervalSince1970 - at > 6 * 3600 else { return }
        running = true
        Task { @MainActor in
            defer { running = false }
            guard let r = try? await acct.api("PUT", TeamCalendar.sharePath, body: body) else { return }   // no network: next time
            if (200..<300).contains(r.1) {
                UserDefaults.standard.set(h + "|" + String(Int(Date().timeIntervalSince1970)), forKey: key)
            } else if TeamCalendar.notThereYet(r.1) {
                notThereUntil = Date().addingTimeInterval(6 * 3600)       // an older server: try again later, no error
            } else {
                AppLog.app("team calendar: server \(r.1)")
            }
        }
    }
}

/// The lead's Home: the team's recent calls and shared calendar, in memory only (D47.9), cleared when the organizations
/// change. Loaded when Home shows Team or All, and every 5 minutes while it does.
@MainActor
final class HomeTeamStore: ObservableObject {
    static let shared = HomeTeamStore()

    struct Call: Identifiable, Equatable { var orgID: String; var item: TeamCalls.Item; var id: String { orgID + "|" + item.id } }

    @Published private(set) var calls: [Call] = []
    @Published private(set) var shared: [TeamCalendar.Shared] = []
    @Published private(set) var loading = false
    private var loadedAt: Date?

    private init() {
        NotificationCenter.default.addObserver(forName: PacenoteAccount.orgsChanged, object: nil, queue: .main) { _ in
            MainActor.assumeIsolated { HomeTeamStore.shared.clear() }
        }
    }

    func clear() { calls = []; shared = []; loadedAt = nil }

    func load(force: Bool = false) async {
        guard !loading, PacenoteAccount.shared.signedIn else { if !PacenoteAccount.shared.signedIn { clear() }; return }
        if !force, let t = loadedAt, Date().timeIntervalSince(t) < 120 { return }
        loading = true; defer { loading = false }
        let now = Date()
        var cs: [Call] = [], sh: [TeamCalendar.Shared] = []
        for o in TeamStore.orgs {
            let f = TeamCalls.Filter(from: now.addingTimeInterval(-14 * 86400), to: now)
            if let r = try? await PacenoteAccount.shared.api("GET", TeamCalls.listPath(org: o.id, filter: f, limit: 10)),
               r.1 == 200, let p = TeamCalls.page(r.0) {
                cs += p.items.map { Call(orgID: o.id, item: $0) }
            }
            let path = TeamCalendar.teamPath(org: o.id, from: now.addingTimeInterval(-3 * 3600), to: now.addingTimeInterval(36 * 3600))
            if let r = try? await PacenoteAccount.shared.api("GET", path), r.1 == 200, let s = TeamCalendar.shared(r.0, org: o.id) {
                sh += s
            }
        }
        calls = cs
        shared = sh.filter { $0.end > now }.sorted { $0.start < $1.start }
        loadedAt = now
    }
}

/// The Home line that tells a person once that their team lead sees their calendar (people who joined a team before
/// this version never see the onboarding again). Nothing is shared before it is seen.
struct TeamCalendarHomeLine: View {
    @ObservedObject private var acct = PacenoteAccount.shared
    @AppStorage(TeamCalendar.noticeKey) private var seen = false

    static func shows(_ acct: PacenoteAccount) -> Bool {
        acct.signedIn && !UserDefaults.standard.bool(forKey: TeamCalendar.noticeKey) && TeamCalendar.hasLead(acct.me?.orgs ?? [])
    }

    var body: some View {
        if !seen && Self.shows(acct) {
            HomeBanner(icon: "◷", title: L("teamcal.home.title"),
                       sub: TeamCalendarSync.enabled ? L("teamcal.home.sub", ["scope": L("teamcal.scope." + TeamCalendarSync.scope.rawValue)])
                                                     : L("teamcal.home.subOff"),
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
    @Environment(\.pnTheme) private var t

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text(L("teamcal.home.section")).pnSection().foregroundStyle(PN.C.text).accessibilityAddTraits(.isHeader).padding(.bottom, 8)
            if rows.isEmpty {
                Text(L("teamcal.home.empty")).font(t.homeText(14)).foregroundStyle(PN.C.text3).padding(.vertical, 10)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .overlay(alignment: .top) { Rectangle().fill(PN.C.rule).frame(height: 1) }
            }
            ForEach(rows.prefix(8)) { r in row(r) }
        }
    }

    private func row(_ r: TeamCalendar.Shared) -> some View {
        let f = DateFormatter(); f.locale = Locale(identifier: L10n.lang == "uk" ? "uk_UA" : "en_US")
        f.dateFormat = Calendar.current.isDateInToday(r.start) ? "HH:mm" : "EEE HH:mm"
        let who = r.ownerName.isEmpty ? L("team.someone") : r.ownerName
        let people = r.attendees > 0 ? L("teamcal.people", ["n": "\(r.attendees)"]) : ""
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
