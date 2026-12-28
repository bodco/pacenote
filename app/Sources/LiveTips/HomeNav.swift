import AppKit
import LiveTipsCore
import SwiftUI

/// Pacenote 0.8.7 (A2): Home is one window with a navigation stack. The call page, the series, the transcript and
/// Statistics are pushed into it with a Back bar (chevron and the previous screen's name) and Command-[. The old
/// window entry points (CallPageWindow, SeriesWindow, InsightsWindow, TranscriptWindow, FollowUpWindow) push here.
@MainActor
final class HomeNav: ObservableObject {
    static let shared = HomeNav()
    enum Route: Hashable {
        case call(String)                    // transcript file
        case series(String)                  // a record's file
        case transcript(String, String?)     // file, moment
        case stats
        case pastCalls                       // 0.9.0: All past calls
        case tracker                         // 0.9.0: the Tracker screen
        case console                         // 0.17.0: the web console in the app (ConsoleTab.swift)
        case upcoming(String)                // 0.9.0: an upcoming call page (StartCallModel id)
        case team                            // 0.20.0 (B9): the Team tab (TeamTab.swift)
        case teamCall(String, String, String) // 0.20.0 (B9): a colleague's call, read only (org, call id, section)
    }
    @Published var path: [Route] = [] {
        // review 17.11: back on Home after a pushed screen (onAppear of Home's root does not fire again there)
        didSet {
            if path.isEmpty && !oldValue.isEmpty { AnalyticsTracker.shared.screen("home") }
            changedAt = ProcessInfo.processInfo.systemUptime     // PB-164: the start of a call page switch (SwitchTiming)
        }
    }
    /// PB-164 (fix round 8): when the screen last changed (monotonic seconds), for the call page's switch timing line.
    private(set) var changedAt: TimeInterval = 0
    @Published var followUp: String?         // the call page whose follow-up panel is open (A3)
    private var reassigned: Any?

    init() {
        // 0.10.1 (A3, roadmap п.9): a call moved to another project; its open screens follow the new path
        reassigned = NotificationCenter.default.addObserver(forName: CallReassignService.changed, object: nil, queue: .main) { n in
            guard let old = n.userInfo?["old"] as? String, let new = n.userInfo?["file"] as? String else { return }
            MainActor.assumeIsolated { HomeNav.shared.retarget(old, to: new) }
        }
    }

    func retarget(_ old: String, to new: String) {
        path = path.map { r in
            switch r {
            case .call(let f) where f == old: return .call(new)
            case .series(let f) where f == old: return .series(new)
            case .transcript(let f, let at) where f == old: return .transcript(new, at)
            default: return r
            }
        }
        if followUp == old { followUp = new }
    }

    func open(_ r: Route) {
        // PB-443: never pushed signed out: the route would show the call after the next sign-in
        guard SignInGate.pass("home", again: { HomeNav.shared.open(r) }) else { return }
        if let app = NSApp.delegate as? AppDelegate { HomeWindow.show(delegate: app) }
        if path.last == r { return }
        path.append(r)
    }

    func back() { if !path.isEmpty { path.removeLast() } }

    func title(_ r: Route) -> String {
        switch r {
        case .call(let f): return CallPageView.title(f)
        case .series(let f): return CallHistory.shared.records.first { $0.file == f }?.title ?? L("series.title", ["title": ""])
        case .transcript(let f, _): return L("call.page.transcript") + " · " + CallPageView.title(f)
        case .stats: return L("home.week.detailsTitle")
        case .pastCalls: return L("home.allPast")
        case .tracker: return L("home.nav.tracker")
        case .console: return L("console.tab")
        case .upcoming(let id): return UpcomingPages.models[id]?.effectiveTitle ?? L("call.title.upcoming")
        case .team: return L("team.tab")
        case .teamCall: return L("team.callPage")
        }
    }

    /// The name on the Back bar of the screen at `index` in the path: the screen below it, or Home.
    func backTitle(at index: Int) -> String { index == 0 ? L("home.nav.home") : title(path[index - 1]) }
}

/// The screen for a route, under a Back bar.
struct HomeRouteView: View {
    let route: HomeNav.Route
    @ObservedObject var nav = HomeNav.shared
    @Environment(\.pnTheme) private var t

    var body: some View {
        let i = nav.path.firstIndex(of: route) ?? 0
        VStack(spacing: 0) {
            // 0.25 (R2): the call pages draw their own bar (‹ Home, what the page is, the actions; boards CP, UP)
            // Daybook: a screen of the side menu needs no way back, the menu is always there
            if !ownBar, !(t.style == .daybook && i == 0 && (route == .console || route == .team)) {
            HStack(spacing: 6) {
                Button { nav.back() } label: {
                    HStack(spacing: 4) {
                        Image(systemName: "chevron.left")
                        Text(nav.backTitle(at: i)).lineLimit(1)
                    }
                }
                .buttonStyle(.pnTertiary)
                .keyboardShortcut("[", modifiers: .command)
                .help(L("nav.back.help"))
                Spacer()
            }
            .padding(.horizontal, 16).padding(.vertical, 8)
            Divider()
            }
            content
        }
        .navigationBarBackButtonHidden(true)
        .background(PN.C.bg)
    }

    private var ownBar: Bool {
        if t.style == .daybook, case .teamCall = route { return true }      // Daybook/DayTeamCall.swift
        switch route { case .call, .upcoming, .tracker, .pastCalls, .series, .stats: return true; default: return false }      // 0.25 (R4): Tracker, All past calls
    }

    @ViewBuilder private var content: some View {
        switch route {
        case .call(let f):
            // 0.8.7 (A3): the follow-up email is the call page's right panel; in a window narrower than 760 pt a sheet
            GeometryReader { g in
                let narrow = g.size.width < 760
                CallPageView(file: f)
                    .inspector(isPresented: Binding(get: { !narrow && nav.followUp == f }, set: { if !$0 && !narrow { nav.followUp = nil } })) {
                        FollowUpView(file: f).inspectorColumnWidth(min: 320, ideal: 380, max: 560)
                    }
                    .sheet(isPresented: Binding(get: { narrow && nav.followUp == f }, set: { if !$0 { nav.followUp = nil } })) {
                        VStack(spacing: 0) {
                            HStack {
                                Text(L("call.page.followup")).pnSection()
                                Spacer()
                                Button(L("common.close")) { nav.followUp = nil }.buttonStyle(.pnSecondary).keyboardShortcut(.cancelAction)
                            }
                            .padding(.horizontal, 20).padding(.top, 14)
                            ScrollView { FollowUpView(file: f) }
                        }
                        .frame(width: 520, height: 600)
                    }
            }
        case .series(let f):
            if let r = CallHistory.shared.records.first(where: { $0.file == f }) { SeriesView(record: r) } else { Text(L("call.page.empty")).padding() }
        case .transcript(let f, let at): TranscriptView(file: f, at: at)
        case .stats: StatsScreen().trackScreen("stats")      // 0.25 (R4, board ST)
        case .pastCalls: PastCallsView()
        case .tracker: TrackerView()
        case .console: ConsoleTabView()
        case .upcoming(let id):
            if let m = UpcomingPages.models[id] { UpcomingCallPage(model: m) } else { Text(L("call.page.empty")).padding() }
        case .team: TeamView()
        case .teamCall(let org, let id, let section): TeamCallPage(orgID: org, callID: id, section: section)
        }
    }
}
