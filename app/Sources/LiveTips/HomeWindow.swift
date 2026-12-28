import AppKit
import SwiftUI
import LiveTipsCore

/// Home, the app's main window (Pacenote 0.8, F3, REDESIGN-SPEC 4): one question, "what is next and am I ready".
/// Left: the next call (or the live one) with its readiness checks and one main action, then Later. Right: On you,
/// This week (no dollars) and Recent. A status line at the bottom says what is connected, in red only when not.
@MainActor
final class HomeWindow {
    static var window: NSWindow?

    static func show(delegate: AppDelegate) {
        guard SignInGate.pass("home", again: { show(delegate: delegate) }) else { return }      // PB-443
        if let w = window {
            w.title = L("home.window.title")
            w.contentMinSize = minContent()      // PB-439: the style may have changed since it opened
            w.makeKeyAndOrderFront(nil)
            NSApp.activate(ignoringOtherApps: true)
            return
        }
        let w = makeWindow(delegate: delegate, autosave: "LiveTipsHome")
        window = w
        AskCenter.watch(w)
        w.center()
        w.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    /// The smallest content: what HomeView asks for (`minWidth` 680, Daybook 552, `minHeight` 560), the window never
    /// under 640 wide (0.8.7.1: narrower, the call page was cut on the right). The hosting controller used to hand the
    /// view's part to the window (PB-439 turned that off), so it is set here.
    static func minContent() -> NSSize {
        NSSize(width: PNThemeModel.shared.style == .daybook ? 640 : 680, height: 560)
    }

    /// PB-439: Home's window as `show` opens it (the notice check opens the same one under a probe-only autosave name).
    /// The hosting controller does not size the window: by default it makes the window's minimum size the content's
    /// minimum, and a long notice at the narrowest width is a column of single letters, so the window grew taller than the
    /// screen, stayed so and saved that frame. The size comes only from `setContentSize`, `contentMinSize` and the user.
    static func makeWindow(delegate: AppDelegate, autosave: String) -> NSWindow {
        let hc = NSHostingController(rootView: Localized { HomeView(app: delegate).noticeBanner() })
        hc.sizingOptions = []
        let w = NSWindow(contentViewController: hc)
        w.tabbingMode = .disallowed      // 0.8.7 (A1): never tabs
        w.title = L("home.window.title")
        w.styleMask.insert(.resizable)
        w.setContentSize(NSSize(width: 1280, height: 860))      // 0.24 (R1): the width of the boards
        w.contentMinSize = minContent()
        w.isReleasedWhenClosed = false
        _ = w.setFrameAutosaveName(autosave)
        WindowFit.cutToScreen(w)      // PB-439: a frame saved taller than the screen comes back cut to it
        return w
    }
}

/// PB-439: a window never bigger than the screen it is on.
enum WindowFit {
    /// `frame` cut to `area` (a screen's visible frame) and moved inside it. Pure, so the check can call it.
    static func cut(_ frame: NSRect, to area: NSRect) -> NSRect {
        var r = frame
        r.size.width = min(r.width, area.width)
        r.size.height = min(r.height, area.height)
        r.origin.x = min(max(r.minX, area.minX), area.maxX - r.width)
        r.origin.y = min(max(r.minY, area.minY), area.maxY - r.height)
        return r
    }

    @MainActor static func cutToScreen(_ w: NSWindow) {
        guard let area = (w.screen ?? NSScreen.main)?.visibleFrame else { return }
        let r = cut(w.frame, to: area)
        if r != w.frame { w.setFrame(r, display: false) }
    }
}

/// The full statistics (Home > This week > Details): the insights dashboard with its period and project filters.
@MainActor
enum InsightsWindow {
    static var window: NSWindow?
    static func show() { HomeNav.shared.open(.stats) }     // 0.8.7 (A2): pushed into Home
}

/// One call ahead: a calendar event (with its Up next setup, if any) or an Up next call without an event.
struct Ahead: Identifiable {
    var id: String
    var event: CalendarService.CalEvent?
    var model: StartCallModel?
    var start: Date
    var end: Date? { event?.end }
    @MainActor var title: String { model?.effectiveTitle ?? event?.title ?? "" }
}

/// 0.9.0 (redesign, owner 2026-11-03): the state of one call, shown as a soft pill and the colour of its dot on the
/// Coming up line and on Recent calls. Colours are by status, never by project.
enum CallState {
    case notReady, ready, preparing, queued, failed, live, recorded, notTranscribed, noBrief

    var color: Color {
        switch self {
        case .notReady, .failed, .noBrief: return PN.C.pending
        case .ready: return PN.C.turn
        case .preparing, .queued: return PN.C.accent
        case .live: return PN.C.danger
        case .recorded: return PN.C.answer
        case .notTranscribed: return PN.C.text3
        }
    }

    /// The dot and pill fill: the bright orange for "not ready" (2026-11-10, owner), the text colour otherwise.
    var dot: Color {
        switch self { case .notReady, .failed, .noBrief: return PN.C.pendingFill; default: return color }
    }

    var text: String {
        switch self {
        case .notReady: return L("home.state.notReady")
        case .ready: return L("home.state.ready")
        case .preparing: return L("badge.preparing")
        case .queued: return L("badge.queued")
        case .failed: return L("badge.failed")
        case .live: return L("home.live")
        case .recorded: return L("home.state.recorded")
        case .notTranscribed: return L("home.state.notTranscribed")
        case .noBrief: return L("home.state.noBrief")
        }
    }
}

extension CallState {
    static func of(_ s: UpNext.PrepState, ai: Bool) -> CallState {
        switch s {
        case .ready: return .ready
        case .running: return .preparing
        case .queued: return .queued
        case .failed: return .failed
        case .none: return ai ? .notReady : .noBrief
        }
    }
}

/// A small soft pill: tinted text on a light fill of the same colour (no loud fills on Home).
struct StatePill: View {
    let state: CallState
    var text: String? = nil
    @Environment(\.pnTheme) private var t
    var body: some View {
        // Redesign review (18.11): "not ready" is the NotReadyLabel of the style (Light: ink on the orange plate,
        // Dark: orange text, no plate); Roadbook and Broadsheet set the pill square in the mono label face.
        let nr = state == .notReady || state == .noBrief || state == .failed
        let fg = nr ? Color(pnHex: t.notreadyText) : state.color
        let bg = nr ? (t.nrBg.map { Color(pnHex: $0) } ?? .clear) : state.dot.opacity(0.16)
        let classic = t.style == .classic
        Text(t.cased(text ?? state.text))
            .font(classic ? .system(size: 11, weight: .semibold) : t.font(.mono, 11, .semibold))
            .tracking(classic ? 0 : t.lblTrack * 11)
            .foregroundStyle(fg)
            .padding(.horizontal, nr && t.nrBg == nil && !classic ? 0 : 7).padding(.vertical, 2)
            .background(bg, in: RoundedRectangle(cornerRadius: classic ? 99 : t.radiusChip))   // PB-74: round in Volya, 0 in Roadbook and Broadsheet
            .lineLimit(1).fixedSize()
    }
}

struct HomeView: View {
    let app: AppDelegate
    @ObservedObject var cal = CalendarService.shared
    @ObservedObject var upnext = UpNext.shared
    @ObservedObject var history = CallHistory.shared
    @ObservedObject var runner = PrepRunner.shared
    @ObservedObject var register = Register.shared
    @ObservedObject var ntasks = NotionTasks.shared
    @ObservedObject var auto = AutoStart.shared            // Pacenote 0.8: "Start tips for ...?" when a call begins
    @ObservedObject var callStart = CallStartState.shared     // PB-99: Starting... on the Start button at once
    @ObservedObject var liveStore = LiveStatusStore.shared
    @ObservedObject var cfgStore = AppConfigStore.shared
    @ObservedObject var regStore = ProjectRegistryStore.shared
    @ObservedObject var outcomes = OutcomeCache.shared
    @ObservedObject var freshness = FreshnessStore.shared
    @ObservedObject var sheetCache = SheetCache.shared
    @State var now = ShotDemo.now
    @State var note = ""
    @State var pickCalendars = false
    @State var showAllCalls = false
    @State var hiddenNow: [String] = []           // 0.9.0: hidden in this session, for Undo
    /// 0.9.0 (phase 3 adds Settings > Modules): the Tracker screen in the navigation; on until the module switch exists.
    @AppStorage("moduleTracker") var trackerOn = true
    /// 0.17.0 (B6b, D39): the organization and project filters of Recent calls (shared with All past calls).
    @AppStorage("callFilterOrg") var filterOrg = ""
    @AppStorage("callFilterProject") var filterProject = ""
    @ObservedObject var acct = PacenoteAccount.shared
    /// PB-115 (SX1): My calls / Team / All for a team lead; the team's part stays in memory (HomeTeamStore).
    @AppStorage("homeCallFilter") var callFilterRaw = TeamCalendar.Filter.mine.rawValue
    @ObservedObject var homeTeam = HomeTeamStore.shared
    @AppStorage(TeamCalendar.noticeKey) var teamCalNoticeSeenBy = ""     // the Home line goes once this account saw it
    @ObservedObject var analysisNotice = CallAnalysisNoticeStore.shared   // PB-15 A16: the evidence notice until "Got it"
    var callFilter: TeamCalendar.Filter { TeamCalendar.filter(callFilterRaw, lead: TeamStore.visible) }

    var status: EngineStatus { liveStore.status }
    var live: Bool { liveStore.isLive }
    var demo: Bool { ProcessInfo.processInfo.environment["LT_SUPPORT_DIR"] != nil }
    /// Shot mode (p090): "", "nocal", "noai" or "first", to picture the integration states on demo data.
    nonisolated(unsafe) static var shotState = ""

    @ObservedObject var nav = HomeNav.shared

    var body: some View {
        Group {
        HStack(spacing: 0) {
            if t.style == .daybook { dayRail }      // the side menu stays on every screen (Daybook/DayHome.swift)
            NavigationStack(path: $nav.path) {
                homeBody.navigationDestination(for: HomeNav.Route.self) { r in HomeRouteView(route: r) }
            }
        }
    }
        .trackScreen("home")
    }

    // MARK: states (rules: what the PM has connected)

    /// Something can write a brief and tips: Claude Code signed in, a Claude API key, or the ChatGPT account route.
    var aiReady: Bool { Self.aiReadyNow() }

    /// Something can write a brief and tips (shared with the call pages).
    @MainActor static func aiReadyNow() -> Bool {
        let demo = ProcessInfo.processInfo.environment["LT_SUPPORT_DIR"] != nil
        let runner = PrepRunner.shared
        if demo { return !["noai", "first"].contains(Self.shotState) }
        let cfg = SettingsModel.live?.config ?? AppConfigStore.shared.config
        if [cfg.ai.prep, cfg.ai.tips, cfg.ai.after].contains(AIRoute.codex) && CodexAccount.cliPath != nil { return true }
        if runner.hasAPIKey { return true }
        if [cfg.ai.prep, cfg.ai.tips, cfg.ai.after].contains(AIRoute.openai) && runner.hasOpenAIKey { return true }
        if [cfg.ai.prep, cfg.ai.tips, cfg.ai.after].contains(AIRoute.gemini) && runner.hasGeminiKey { return true }
        return runner.loggedIn == true || (runner.loggedIn == nil && PrepRunner.claudePath != nil)
    }
    var calendarOn: Bool { demo ? !["nocal", "first"].contains(Self.shotState) : cal.hasSource }
    var firstLaunch: Bool { demo ? Self.shotState == "first" : (!aiReady && !calendarOn && history.records.isEmpty) }

    // MARK: layout (0.24, R1: boards HM-Home, HS-HomeStates, HB-HomeBanners)
    // The header, then the banners, then the hero over a heavy line (the next call with the rest of the day on the
    // right, or the state of the day), then Recent calls next to This week. The same layout in every style.

    @Environment(\.pnTheme) var t
    @ObservedObject var updates = UpdateService.shared

    /// Something shows in the banner band over the hero (the hero then takes its short form, board HB).
    var bannersOn: Bool {
        if demo && Self.shotState == "banners" { return true }
        if !note.isEmpty || updates.newVersion != nil || (auto.suggestion != nil && !live) { return true }
        guard acct.signedIn else { return false }
        if !acct.invites.isEmpty || (!TeamCalendar.noticeSeen(teamCalNoticeSeenBy, me: TeamCalendarSync.me) && TeamCalendarHomeLine.shows(acct)) { return true }
        if EvidenceNoticeHomeLine.shows(acct) { return true }      // PB-15 A16
        if AnalysisAvailableHomeLine.org(acct) != nil { return true }   // PB-15 A19
        let done = OrgSetupMemory.done
        return acct.me?.orgs.contains { OrgSetup.offered($0, done: done) } ?? false
    }

    var homeBody: some View {
        Group {
        if t.style == .volya { volyaHomeBody }      // PB-77 (Volya layouts, Sources/LiveTips/Volya/VolyaHome.swift): same state, its own layout
        else if t.style == .daybook { dayHomeBody }     // the Day screen (Sources/LiveTips/Daybook): same state, its own layout
        else {
        VStack(spacing: 0) {
            header
            Rectangle().fill(PN.C.rule).frame(height: 1)
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    if bannersOn { banners }
                    hero
                    if showAllCalls && calendarOn && !firstLaunch { comingUp }
                    if !firstLaunch { lower }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
        .background(PN.C.bg)
        }
        }
        .frame(minWidth: t.style == .daybook ? 552 : 680, minHeight: 560)
        .onAppear { tick(); cal.refresh(); history.scan(); upnext.pruneHeld(); upnext.adoptPreparedEvents(); register.importOnce(); ntasks.keepFresh()
                    runner.refreshAuth(); if acct.signedIn { Task { await acct.loadInvites() } }
                    if demo && Self.shotState == "coming" { showAllCalls = true }
                    UpdateService.shared.maybePrompt()       // 0.23.0: the update window, once Home is up
                    PlatformHealthModel.shared.poll(); IntegrationHealthModel.shared.refresh() }     // PB-13
        .onDrop(of: [.fileURL], isTargeted: nil) { items in          // 0.8.6 (B): drop a recording on Home
            _ = items.first?.loadObject(ofClass: URL.self) { u, _ in
                if let u = u, TranscribeWindow.accepts(u) { DispatchQueue.main.async { MainActor.assumeIsolated { TranscribeWindow.show(file: u) } } }
            }
            return true
        }
        .onReceive(Timer.publish(every: 60, on: .main, in: .common).autoconnect()) { _ in let span = ActionTrail.span(UITimerPolicy.tickName("home_upnext")); defer { span.end() };     // PB-274: not a UI timer (Up next adopts prepared events), runs hidden too
            upnext.adoptPreparedEvents()
            PlatformHealthModel.shared.poll(); IntegrationHealthModel.shared.refresh()     // PB-13: staff badge (15 min), fading rows
        }
        .task(id: callFilter) { if callFilter.showsTeam { await homeTeam.load(force: true) } }      // PB-115
        .periodicTick("home", every: 2) { tick() }
    }

    func tick() {
        now = ShotDemo.now
        if callFilter.showsTeam { homeTeam.refreshIfDue(now) }       // PB-115 r7: every 5 minutes, at once after a clear
    }

    // MARK: header (HM): the mark, Home / Tracker / Team / Console, the organization filter, AI ok or the problems
    // pill, search, transcribe, refresh, Settings, Plan a call, Call now

    var header: some View {
        HStack(alignment: .center, spacing: 12) {
            PacenoteSymbol(height: 26).accessibilityLabel(L("app.name"))
            if !VariantBadgeText.text.isEmpty { VariantBadge(text: VariantBadgeText.text) }     // PB-278: "Dev" next to the mark; Prod draws nothing
            HStack(spacing: 22) {
                navTab(L("home.nav.home"), selected: true) { nav.path = [] }
                if trackerOn { navTab(L("home.nav.tracker"), selected: false) { nav.open(.tracker) } }
                // 0.17.0: the console, for someone who runs something in an organization, or for staff
                // 0.20.0 (B9, D47.2): the team's calls, for a team lead or C-level whose plan opens manager_view
                if TeamStore.visible { navTab(L("team.tab"), selected: false) { nav.open(.team) } }
                if acct.me?.showsConsole == true {
                    // PB-13: staff see the Platform health check's Warning or Alarm as a dot after the title
                    HStack(spacing: 5) {
                        navTab(L("console.tab"), selected: false) { nav.open(.console) }
                        if acct.me?.staff == true { PlatformHealthBadge() }
                    }
                }
            }
            .padding(.leading, 10)
            .frame(maxHeight: .infinity)
            orgFilter.padding(.leading, 10)
            Spacer(minLength: 8)
            IntegrationHealthIcon()      // PB-13: Notion and HubSpot problems for this user, hidden while all is well
            statusPill
            ViewThatFits(in: .horizontal) { headerButtons(icons: false); headerButtons(icons: true) }
        }
        .padding(.leading, 32).padding(.trailing, 20)
        .frame(height: 56)
    }

    /// A tab of the main navigation: the display face, a 3 pt line in the link colour under the open one.
    func navTab(_ title: String, selected: Bool, run: @escaping () -> Void) -> some View {
        Button(action: run) {
            Text(t.cased(title))
                .font(t.style == .classic ? .system(size: 15, weight: selected ? .semibold : .regular) : t.font(.display, t.tabSize, selected ? .heavy : .semibold))
                .tracking(t.style == .classic ? 0 : t.bTrack * t.tabSize)
                .foregroundStyle(selected ? PN.C.text : PN.C.text2)
                .frame(maxHeight: .infinity)
                .overlay(alignment: .bottom) { Rectangle().fill(selected ? PN.C.accent : Color.clear).frame(height: 3) }
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(selected ? .isSelected : [])
    }

    /// The organization filter of the boards sits in the header; it filters Recent calls (shared with All past calls).
    @ViewBuilder var orgFilter: some View {
        if let me = acct.me, me.showsOrgFilter {
            Menu {
                Button(L("org.filter.all")) { filterOrg = "" }
                Divider()
                ForEach(me.orgs) { o in Button(o.name) { filterOrg = o.id } }
            } label: {
                HomeField(text: filterOrg.isEmpty ? L("org.filter.all") : (me.org(filterOrg)?.name ?? L("org.filter.all")))
            }
            .menuStyle(.button).buttonStyle(.plain).menuIndicator(.hidden).fixedSize()
            .help(L("org.filter.help"))
        }
    }

    func headerButtons(icons: Bool) -> some View {
        HStack(spacing: 8) {
        HStack(spacing: 2) {
            if history.records.isEmpty {
                HomeIconButton(symbol: "magnifyingglass", label: L("memory.afterFirst")) { StartCallWindow.show(delegate: app) }.opacity(0.5)
            } else {
                HomeIconButton(symbol: "magnifyingglass", label: L("memory.help")) { MemoryWindow.show() }.keyboardShortcut("f", modifiers: .command)
            }
            // 0.8.6 (B), owner 2026-11-03: Transcribe stays in the header, next to search
            HomeIconButton(symbol: "waveform", label: L("tr.window")) { TranscribeWindow.show() }
            if calendarOn { CalendarRefreshButton(place: "home", shortcut: true).frame(width: 32, height: 32) }
            HomeIconButton(symbol: "slider.horizontal.3", label: L("home.settings")) { SettingsWindow.show() }
        }
        if !live {
            HStack(spacing: 8) {
                if icons {
                    HomeIconButton(symbol: "calendar.badge.plus", label: L("home.planCall")) { StartCallWindow.show(delegate: app, planOnly: true) }
                } else {
                    Button(L("home.planCall")) { StartCallWindow.show(delegate: app, planOnly: true) }
                        .buttonStyle(PNQuietButtonStyle()).help(L("home.planCall.help")).fixedSize()
                }
                // Theme pass (19.11): "New call ⌘N", quiet. It opens Get ready for an untitled call (StartCallWindow.startNow),
                // not the next meeting, so it must not read as a second way to start that meeting.
                Button { StartCallWindow.startNow(delegate: app) } label: {
                    HStack(spacing: 7) {
                        Image(systemName: "plus").font(.system(size: 10, weight: .bold))
                        Text(L("home.callNow"))
                        if !icons { Text("⌘N").font(t.homeMono(11)).foregroundStyle(PN.C.text3).textCase(nil) }
                    }
                }
                .buttonStyle(PNQuietButtonStyle()).keyboardShortcut("n", modifiers: .command).help(L("home.newCall.help")).fixedSize()
            }
            .padding(.leading, 6)
        }
        }
        .fixedSize()
    }

    /// 0.9.0: what the old status line and Finish setup said, as one pill shown only when something needs the PM.
    struct Problem: Identifiable { var id: String; var text: String; var run: () -> Void }

    var problems: [Problem] {
        if demo && Self.shotState == "pill" {
            return [Problem(id: "install", text: L("home.finish.install"), run: {}), Problem(id: "notion", text: L("home.status.notionStale"), run: {}),
                    Problem(id: "limit", text: L("home.status.limit"), run: {})]
        }
        if demo && !Self.shotState.isEmpty && !firstLaunch {
            return (aiReady ? [] : [Problem(id: "ai", text: L("home.pill.claude"), run: {})]) + (calendarOn ? [] : [Problem(id: "cal", text: L("home.status.noCalendars"), run: {})])
        }
        guard !demo, !firstLaunch else { return [] }
        let cfg = cfgStore.config
        var out: [Problem] = []
        // 0.24.1 (F6): the same readiness answer as every start button
        if !liveStore.engineProblems.isEmpty || CallReadyState.shared.blocked { out.append(Problem(id: "install", text: L("home.finish.install"), run: { SetupWindow.show() })) }
        if !aiReady { out.append(Problem(id: "ai", text: L("home.pill.claude"), run: { SettingsWindow.show(tab: "ai") })) }
        if !calendarOn { out.append(Problem(id: "cal", text: L("home.status.noCalendars"), run: { SettingsWindow.show(tab: "calendars") })) }
        // INT5: the local copy is optional; only a copy that was turned on and is stale or failing is a problem
        if !cfg.workRoot.isEmpty, SettingsWindow.model.notionConnected, liveStore.mirrorMode != "none",
           liveStore.mirrorStatus.health() != "ok" {
            out.append(Problem(id: "notion", text: L("home.status.notionStale"), run: { SettingsWindow.show(tab: "notion") }))
        }
        if liveStore.monthSpent >= cfg.budget.monthlyHardUSD * 0.9 {
            out.append(Problem(id: "limit", text: L("home.status.limit"), run: { SettingsWindow.show(tab: "ai") }))
        }
        if cfg.nameAliases.isEmpty {
            out.append(Problem(id: "name", text: L("home.finish.name"), run: { SettingsWindow.show(tab: "general") }))
        }
        return out
    }

    /// "AI ok" (HM), or in its place the problems pill (HB row 2): one problem is a button, several open a menu.
    @ViewBuilder var statusPill: some View {
        let ps = problems
        if ps.isEmpty {
            HomeAIStatus()
        } else if ps.count == 1, let p = ps.first {
            Button(action: p.run) { HomeProblemPill(text: p.text) }.buttonStyle(.plain).fixedSize()
        } else {
            Menu { ForEach(ps) { p in Button(p.text, action: p.run) } } label: { HomeProblemPill(text: L("home.pill.n", ["n": "\(ps.count)"]) + " ▾") }
                .menuStyle(.button).buttonStyle(.plain).menuIndicator(.hidden).fixedSize()
                .accessibilityLabel(L("home.pill.n", ["n": "\(ps.count)"]))
        }
    }

    // MARK: banners (HB row 1): auto-start, the update, an invitation, an organization to set up

    var banners: some View {
        VStack(alignment: .leading, spacing: 10) {
            if demo && Self.shotState == "banners" { demoBanners }
            if let e = auto.suggestion, !live { autoBanner(e) }
            KeyRejectedHomeLine()  // PB-97: an API key the provider rejected, with Fix
            UpdateHomeLine()      // 0.23.0 (Bohdan 18.11): the update banner at the top
            InvitesHomeLine()     // 0.17.0 (B6b): "Mike invited you to Acme · Join…"
            OrgSetupHomeLine()    // 0.17.0 (5.3): "Acme is ready. Set it up…" for its owner
            TeamCalendarHomeLine()   // PB-115: once, "Your team lead sees your calendar"
            EvidenceNoticeHomeLine() // PB-15 A16: "Your organization now shares the evidence..." until Got it
            AnalysisAvailableHomeLine() // PB-15 A19: "Call analysis is available. Set it up" for the owner
            SX3PendingBanner()       // PB-122-int-C (D7): "Files waiting for the server: N"
            if !note.isEmpty { Text(note).font(t.homeText(14)).foregroundStyle(PN.C.notreadyText) }
            if SystemProbe.isHelperError(note) { CopyDiagnosticsButton() }     // PB-243: the helper error card
            if EngineGate.isSentence(note) { InstallComponentsButton() }      // PB-430
        }
        .padding(.horizontal, 32).padding(.top, 20)
    }

    /// Pacenote 0.8 (idea 08): "Start tips for Orbit weekly?" when a meeting app is on at a calendar call.
    func autoBanner(_ e: CalendarService.CalEvent) -> some View {
        let m = auto.model(for: e)
        let starting = callStart.starting != nil       // PB-99: Starting... with a spinner, no second click
        return HomeBanner(icon: "◉", title: L("auto.title", ["title": e.title]),
                          sub: m.target.isEmpty ? L("auto.chooseProject") : L("auto.body", ["project": m.targetName]),
                          edge: PN.C.rec, iconFill: PN.C.rec, iconInk: .white,
                          later: (L("auto.notNow"), { auto.dismiss() }), go: starting ? L("call.starting") : L("home.startTips"),
                          goDisabled: starting, busy: starting) { auto.accept() }
    }

    /// Shot mode only: the four banners of the board, on demo data.
    @ViewBuilder var demoBanners: some View {
        HomeBanner(icon: "◉", title: L("auto.title", ["title": "Northwind discovery call"]), sub: L("auto.body", ["project": "Northwind"]),
                   edge: PN.C.rec, iconFill: PN.C.rec, iconInk: .white, later: (L("auto.notNow"), {}), go: L("home.startTips")) {}
        HomeBanner(icon: "↑", title: L("upd.home.ready", ["v": "0.24.0"]), sub: L("upd.youHave", ["v": "0.23.0"]),
                   edge: PN.C.accent, iconFill: PN.C.accentFill, iconInk: PN.C.onAccent, later: (L("upd.later"), {}), go: L("upd.home.install")) {}
        HomeBanner(icon: "+", title: "Mike Reed invited you to Acme (team Delivery)", sub: L("org.invite.more", ["n": "1"]),
                   edge: PN.C.answer, iconFill: PN.C.answer, iconInk: PN.C.bg, later: (L("org.invite.decline"), {}), go: L("org.invite.join")) {}
        HomeBanner(icon: "◆", title: L("orgsetup.home", ["org": "Acme"]), sub: L("orgsetup.homeSub"),
                   edge: PN.C.text3, iconFill: PN.C.text, iconInk: PN.C.bg, later: (L("orgsetup.notNow"), {}), go: L("orgsetup.start")) {}
    }

    // MARK: calls ahead

    var ahead: [Ahead] {
        if demo && Self.shotState == "empty" { return [] }
        var rows: [Ahead] = []
        var used = Set<ObjectIdentifier>()
        let ce = CallEngine.shared
        let liveKey = ce.isRunning ? EditLog.seriesKey(ce.renamed ?? (ce.callRequest["title"] as? String) ?? "") : ""
        let visibleItems = upnext.visible(callLive: live)
        for e in (calendarOn ? cal.upcoming(now) : []) {
            // 2026-10-28 (owner): the call being recorded is shown once, as live, not again as ahead.
            if ce.isRunning, e.has(ce.liveEventID) || (!liveKey.isEmpty && EditLog.seriesKey(e.title) == liveKey && e.start <= now.addingTimeInterval(15 * 60)) { continue }
            let m = visibleItems.first { e.has($0.calEventID) }
            if let m = m { used.insert(ObjectIdentifier(m)) }
            rows.append(Ahead(id: e.id, event: e, model: m, start: e.start))
        }
        for m in visibleItems where !used.contains(ObjectIdentifier(m)) {
            rows.append(Ahead(id: m.id.uuidString, event: nil, model: m, start: m.callDate))
        }
        return rows.sorted { $0.start < $1.start }
    }

    /// The next call: an Up next call, or an event that began less than 5 minutes ago.
    var nextCall: Ahead? { live ? nil : ahead.first { $0.event == nil || $0.start > now.addingTimeInterval(-5 * 60) } }

    func overlaps(_ r: Ahead, _ rows: [Ahead]) -> [CalendarService.CalEvent] {
        guard let e = r.event else { return [] }
        return rows.compactMap(\.event).filter { $0.id != e.id && e.overlaps($0) }
    }

    func platform(_ e: CalendarService.CalEvent?) -> String {
        guard let l = e?.link?.lowercased() else { return "" }
        if l.contains("zoom") { return "Zoom" }
        if l.contains("meet.google") { return "Google Meet" }
        if l.contains("teams") { return "Microsoft Teams" }
        return ""
    }

    /// "Emily R., Jake T. and Sarah M."
    static func peopleLine(_ names: [String]) -> String {
        let n = names.prefix(4).map { $0 }
        guard n.count > 1 else { return n.first ?? "" }
        return n.dropLast().joined(separator: ", ") + L("home.card.and") + (n.last ?? "")
    }

    func state(of r: Ahead) -> CallState {
        // 2026-11-06 (owner: "Get ready > Prepare closes the window and nothing happens"): a preparation running or
        // waiting for a call whose calendar time has already begun showed the plain "in progress" card, so the prep
        // was invisible. A running or queued preparation now wins over "in progress".
        if let m = r.model, [.running, .queued].contains(upnext.prepState(m)) {
            return upnext.prepState(m) == .running ? .preparing : .queued
        }
        if r.event?.relative(now) == "in progress" { return .live }
        guard let m = r.model else { return aiReady ? .notReady : .noBrief }
        switch upnext.prepState(m) {
        case .ready: return .ready
        case .running: return .preparing
        case .queued: return .queued
        case .failed: return .failed
        case .none: return aiReady ? .notReady : .noBrief
        }
    }

    func tag(_ r: Ahead, _ st: CallState) -> (HomeTag, String) {
        let s = SheetBadges.state(r.model, st)
        return (HomeTag.of(s), SheetBadges.text(r.model, st) ?? s.text)
    }

    static func hhmm(_ d: Date) -> String { let f = DateFormatter(); f.dateFormat = "HH:mm"; return f.string(from: d) }

    /// "Tue 17 Nov, 10:23"
    var todayLine: String {
        let df = DateFormatter()
        df.locale = Locale(identifier: L10n.lang == "uk" ? "uk_UA" : "en_US")
        df.setLocalizedDateFormatFromTemplate("EEEdMMM")
        return df.string(from: now) + ", " + Self.hhmm(now)
    }

    // MARK: hero (HM, HS): one state of the day over a heavy line

    @ViewBuilder var hero: some View {
        if live { heroGrid { liveHero } aside: { laterAside } }
        else if firstLaunch { welcome }
        else if !calendarOn { noCalendar }
        else if let n = nextCall {
            if bannersOn || showAllCalls { shortHero(n) } else { heroGrid { callHero(n) } aside: { laterAside } }
        }
        else { emptyHero }
    }

    /// The hero on the left, the rest of the day on the right (430 pt); in a narrow window the day goes under it.
    func heroGrid<A: View, B: View>(@ViewBuilder _ left: () -> A, @ViewBuilder aside: () -> B) -> some View {
        let l = left(), r = aside()
        return VStack(spacing: 0) {
            ViewThatFits(in: .horizontal) {
                HStack(alignment: .top, spacing: 0) {
                    l.padding(.horizontal, 32).padding(.top, 28).padding(.bottom, 30)
                        .frame(minWidth: 500, maxWidth: .infinity, alignment: .topLeading)
                    r.padding(.leading, 28).padding(.trailing, 32).padding(.top, 28).padding(.bottom, 24)
                        .frame(width: 430, alignment: .topLeading).frame(maxHeight: .infinity, alignment: .top)
                        .background(PN.C.surface2)
                }
                .fixedSize(horizontal: false, vertical: true)
                VStack(alignment: .leading, spacing: 0) {
                    l.padding(.horizontal, 32).padding(.top, 28).padding(.bottom, 30).frame(maxWidth: .infinity, alignment: .leading)
                    r.padding(.horizontal, 32).padding(.vertical, 22).frame(maxWidth: .infinity, alignment: .leading).background(PN.C.surface2)
                }
            }
            heavyRule
        }
    }

    var heavyRule: some View { Rectangle().fill(PN.C.ruleStrong).frame(height: t.ruleHeavy) }

    /// "Next call in" + "37 min": in Roadbook one line as large as the number (theme pass, 19.11: scale, no yellow plate;
    /// the yellow belongs to the main button); in Classic a small line over a large number. A fill only for the live call.
    func countdownView(pre: String, num: String, unit: String, fill: Color? = nil, ink: Color? = nil, timer: Date? = nil) -> some View {
        let c = t.countdown
        let w = t.heroWeight
        let numFont = t.homeDisplay(c.num, w), unitFont = t.homeDisplay(c.unit, w)
        let track = t.numTrack * c.num
        let plate = HStack(alignment: .firstTextBaseline, spacing: 0) {
            if let d = timer { (ShotDemo.active ? Text(ShotDemo.elapsed(since: d)) : Text(d, style: .timer)).monospacedDigit().font(numFont).tracking(track) }
            else { Text(num).font(numFont).tracking(track) }
            if !unit.isEmpty { Text(" " + t.cased(unit)).font(unitFont) }
        }
        .foregroundStyle(ink ?? PN.C.text)
        .padding(.horizontal, fill == nil ? 0 : max(t.plateInset, 8))
        .background(fill ?? .clear)
        .lineLimit(1).minimumScaleFactor(0.4)
        let preText = Text(t.cased(pre)).font(t.homeDisplay(c.pre, w)).tracking(t.style == .broadsheet ? -0.02 * c.pre : 0).foregroundStyle(PN.C.text)
        return Group {
            if c.preOwnLine {
                VStack(alignment: .leading, spacing: 4) { preText; plate }
            } else {
                ViewThatFits(in: .horizontal) {
                    HStack(alignment: .firstTextBaseline, spacing: 18) { preText.fixedSize(); plate.fixedSize() }
                    VStack(alignment: .leading, spacing: 0) { preText.lineLimit(1).minimumScaleFactor(0.5); plate }
                }
            }
        }
        .accessibilityElement(children: .combine)
    }

    func heroTitle(_ text: String, help: String, size: CGFloat? = nil, run: @escaping () -> Void) -> some View {
        let z = size ?? t.titleSize
        return Button(action: run) {
            Text(text).font(t.homeDisplay(z, size == nil ? t.titleWeight : t.heroWeight)).tracking(t.dTrack * z)
                .foregroundStyle(PN.C.text).lineLimit(2).multilineTextAlignment(.leading)
                .fixedSize(horizontal: false, vertical: true)
        }
        .buttonStyle(.plain).help(help)
        .accessibilityAddTraits(.isHeader)
    }

    func heroPrimary(_ title: String, glyph: String = "↵", run: @escaping () -> Void) -> some View {
        Button(action: run) {
            HStack(spacing: 10) { Text(title); Text(glyph).font(t.homeMono(11)).textCase(nil) }
        }
        .buttonStyle(PNHeroButtonStyle()).fixedSize()
    }

    func countdown(_ r: Ahead) -> (pre: String, num: String, unit: String) {
        let m = Int((r.start.timeIntervalSince(now) / 60).rounded())
        let at = Self.hhmm(r.start)
        if m <= 0 { return (L("home.hero.now"), at, "") }
        if m <= 5 { return (L("home.hero.startsIn"), "\(m)", L("home.hero.min")) }
        if m < 90 { return (L("home.hero.nextIn"), "\(m)", L("home.hero.min")) }
        if ShotDemo.isToday(r.start) { return (L("home.hero.nextAt"), at, "") }
        if ShotDemo.isTomorrow(r.start) { return (L("home.hero.tomorrowAt"), at, "") }
        let df = DateFormatter(); df.locale = Locale(identifier: L10n.lang == "uk" ? "uk_UA" : "en_US"); df.setLocalizedDateFormatFromTemplate("EEEdMMM")
        return (L("home.hero.on", ["d": df.string(from: r.start)]), at, "")
    }

    /// "Tue 17 Nov, 10:23 · next: 11:00-11:30 · Orbit · Google Meet"
    func metaLine(_ r: Ahead) -> String {
        let times = Self.hhmm(r.start) + (r.end.map { "-" + Self.hhmm($0) } ?? "")
        let proj = r.model.map { $0.target.isEmpty ? "" : $0.targetName } ?? ""
        return [todayLine, L("home.meta.next", ["t": times]), proj, platform(r.event)].filter { !$0.isEmpty }.joined(separator: " · ")
    }

    func briefLine(_ r: Ahead, _ st: CallState) -> String {
        let fresh = r.model.flatMap { Freshness.check($0) }
        switch st {
        case .ready: return fresh?.stale == true ? fresh!.line : L("home.brief.ready")
        case .preparing: return L("home.check.preparing", ["p": "\(Int(runner.progress * 100))"])
        case .queued: return L("badge.queued")
        case .failed: return r.model?.prepFailReason.map { L("home.noBriefWhy", ["why": $0]) } ?? L("home.noBriefForCall")      // PB-163, PB-192
        case .noBrief: return L("home.recordsOnly")
        case .live: return L("home.hero.inProgress")
        default: return L("home.hero.takes")
        }
    }

    func overlapLines(_ r: Ahead) -> some View {
        ForEach(overlaps(r, ahead), id: \.id) { e in
            HStack(spacing: 10) {
                HomeTagView(kind: .notReady, text: L("home.tag.overlap"))
                Text(L("home.check.overlaps", ["title": e.title]) + ", " + Self.hhmm(e.start) + "-" + Self.hhmm(e.end))
                    .font(t.homeText(14)).foregroundStyle(PN.C.text2).lineLimit(1)
                HomeLink(L("home.overlap.hide")) { hide(e.id) }
            }
        }
    }

    /// The next call (HM; HS row 1): when, how long until it, what it is, who is on it, whether it is ready,
    /// one big button, one bordered button and one link.
    func callHero(_ r: Ahead) -> some View {
        let st = state(of: r)
        let (k, txt) = tag(r, st)
        let c = countdown(r)
        let people = Self.peopleLine(r.event?.attendees ?? r.model?.participants ?? [])
        return VStack(alignment: .leading, spacing: 14) {
            HomeMeta(text: metaLine(r))
            if t.style == .broadsheet {
                // Theme pass (19.11): Broadsheet's headline is the meeting; under it one line with the countdown and readiness
                heroTitle(r.title, help: L("home.openCall.help"), size: 60) { openCall(r) }
                HStack(alignment: .firstTextBaseline, spacing: 14) {
                    Text([c.pre, c.num, c.unit].filter { !$0.isEmpty }.joined(separator: " ")).font(t.homeText(17, .heavy)).foregroundStyle(PN.C.text)
                    if let e = r.event { Text(Self.hhmm(e.start) + "-" + Self.hhmm(e.end)).font(t.homeText(17)).foregroundStyle(PN.C.text3) }
                    HomeTagView(kind: k, text: txt)
                }
                .lineLimit(1).accessibilityElement(children: .combine)
                if !people.isEmpty { Text(L("home.hero.people", ["people": people])).font(t.homeText(15)).foregroundStyle(PN.C.text2) }
                Text(briefLine(r, st)).font(t.homeText(15)).foregroundStyle(PN.C.text2)
                    .lineLimit(2).help(briefLine(r, st))      // PB-163 design: a long prep failure reason stays at 2 lines
            } else {
                countdownView(pre: c.pre, num: c.num, unit: c.unit)
                heroTitle(r.title, help: L("home.openCall.help")) { openCall(r) }
                if !people.isEmpty { Text(L("home.hero.people", ["people": people])).font(t.homeText(15)).foregroundStyle(PN.C.text2) }
                HomeTagView(kind: k, text: txt, big: true, sub: "· " + briefLine(r, st)).help(briefLine(r, st))   // PB-163: the full reason
            }
            overlapLines(r)
            ViewThatFits(in: .horizontal) {
                HStack(spacing: 12) { heroButtons(r, st, link: true) }
                VStack(alignment: .leading, spacing: 10) { HStack(spacing: 12) { heroButtons(r, st, link: false) }; heroLink(r, st) }
            }
            .padding(.top, 4)
        }
    }

    /// Theme pass (19.11, owner): the main action follows what exists (a brief or not) and whether the meeting has
    /// begun, never the countdown. No brief: Prepare brief (opens Get ready, as before) + Start without prep. Preparing:
    /// the progress on the main button + Start call now (the brief joins the call when it is ready). Brief ready: View brief
    /// + Start call. The meeting has begun: Start call, labelled with what it opens. No AI: Start call + Connect AI.
    struct HeroActions {
        var primary: String
        var busy: Double? = nil            // a running preparation: its progress, the button shows it and does nothing
        var run: () -> Void
        var second: String
        var secondPlay = false
        var secondRun: () -> Void
        var secondBusy = false             // PB-99: the second button is a Start being started: Starting..., disabled
    }

    /// PB-99: while a call is being started, its Start button says Starting... and takes no click (a primary Start shows
    /// like a running preparation, a second one is disabled with a spinner).
    func heroActions(_ r: Ahead, _ st: CallState) -> HeroActions {
        var a = heroActions0(r, st)
        guard callStart.starting != nil else { return a }
        switch st {
        case .live where !live, .noBrief:
            a.primary = L("call.starting"); a.busy = 0; a.run = {}
        case .live: break                  // a live call: Switch asks first, nothing starts from the click
        default:
            a.secondBusy = true; a.secondRun = {}
        }
        return a
    }

    func heroActions0(_ r: Ahead, _ st: CallState) -> HeroActions {
        switch st {
        case .ready:
            return HeroActions(primary: L("home.viewBrief"), run: { openCall(r, tab: "sheet") }, second: L("home.startCall"), secondPlay: true, secondRun: { start(r) })
        case .live:
            if live { return HeroActions(primary: L("home.switch"), run: { start(r) }, second: HomePrepEstimate.label, secondRun: { prepare(r) }) }
            let app = platform(r.event)
            return HeroActions(primary: app.isEmpty ? L("home.startCall.tips") : L("home.startCall.app", ["app": app]), run: { start(r) },
                               second: HomePrepEstimate.label, secondRun: { prepare(r) })
        case .preparing:
            return HeroActions(primary: L("home.check.preparing", ["p": "\(Int(runner.progress * 100))"]), busy: runner.progress, run: {},
                               second: L("home.hero.startNow"), secondPlay: true, secondRun: { start(r) })
        case .queued:
            return HeroActions(primary: L("badge.queued"), busy: 0, run: {}, second: L("home.hero.startNow"), secondPlay: true, secondRun: { start(r) })
        case .noBrief:
            return HeroActions(primary: L("home.startCall"), run: { start(r) }, second: L("home.hero.connectAI"), secondRun: { SettingsWindow.show(tab: "ai") })
        case .failed:      // PB-192: the preparation failed: the card says "No brief for this call" and offers Retry and Start anyway
            return HeroActions(primary: L("home.prepRetry"), run: { prepare(r) }, second: L("home.startAnyway"), secondPlay: true, secondRun: { start(r) })
        default:
            return HeroActions(primary: HomePrepEstimate.label, run: { prepare(r) }, second: L("home.startWithoutPrep"), secondPlay: true, secondRun: { start(r) })
        }
    }

    /// The main button: the accent fill; while a preparation runs, its progress in it and no action.
    @ViewBuilder func heroMain(_ a: HeroActions, height: CGFloat) -> some View {
        if let p = a.busy {
            Text(a.primary)
                .font(height >= 44 ? t.heroFont : t.buttonFont).tracking(t.style == .classic ? 0 : t.bTrack * (height >= 44 ? t.bigBtn : t.bSize))
                .textCase(t.caps ? .uppercase : nil).foregroundStyle(PN.C.onAccent)
                .padding(.horizontal, height >= 44 ? 26 : 20).frame(height: height)
                .background(alignment: .leading) {
                    GeometryReader { g in
                        ZStack(alignment: .leading) {
                            PN.C.accentFill
                            Color.black.opacity(0.12).frame(width: g.size.width * max(0, min(1, p)))
                        }
                    }
                }
                .overlay(Rectangle().strokeBorder(t.framedAccent ? PN.C.actEdge : Color.clear, lineWidth: 2))
                .clipShape(PNRoundRect(radius: t.corner((height >= 44 ? 12 : 9), .button)))
                .fixedSize()
                .accessibilityElement(children: .combine).accessibilityAddTraits(.updatesFrequently)
        } else if height >= 44 {
            heroPrimary(a.primary, glyph: "↵", run: a.run).keyboardShortcut(.defaultAction)
        } else {
            Button(a.primary, action: a.run).buttonStyle(PNSolidButtonStyle(height: height)).keyboardShortcut(.defaultAction).fixedSize()
        }
    }

    func heroSecond(_ a: HeroActions, height: CGFloat) -> some View {
        Button(action: a.secondRun) {
            if a.secondBusy { CallStartLabel(title: a.second, busy: true) }     // PB-99
            else {
                HStack(spacing: 8) {
                    if a.secondPlay { Image(systemName: "play").font(.system(size: height >= 44 ? 12 : 10, weight: .bold)) }
                    Text(a.second)
                }
            }
        }
        .buttonStyle(PNOutlineButtonStyle(height: height)).fixedSize().disabled(a.secondBusy)
    }

    @ViewBuilder func heroButtons(_ r: Ahead, _ st: CallState, link: Bool) -> some View {
        let a = heroActions(r, st)
        heroMain(a, height: 48)
        heroSecond(a, height: 48)
        if link { heroLink(r, st).padding(.leading, 8) }
    }

    @ViewBuilder func heroLink(_ r: Ahead, _ st: CallState) -> some View {
        if st == .ready { HomeLink(L("talk.prepareAgain"), size: 15) { prepare(r) } }
        else if st == .preparing || st == .queued {
            HomeLink(L("common.cancel"), size: 15, color: PN.C.text2) { if st == .preparing { runner.cancel() } else if let m = r.model { upnext.unqueue(m) } }
        }
        else { HomeLink(L("home.hero.openPage"), size: 15) { openCall(r) } }
    }

    /// The short hero (HB): over banners or with Coming up open, the next call on one line.
    func shortHero(_ r: Ahead) -> some View {
        let st = state(of: r)
        let (k, txt) = tag(r, st)
        let c = countdown(r)
        let w = t.heroWeight
        // PB-74 (Volya spec 4.2): no big numbers in Volya, the line takes the countdown's title size
        let quiet = t.style == .volya || t.style == .daybook
        let preSize: CGFloat = quiet ? t.countdown.pre : 44, numSize: CGFloat = quiet ? t.countdown.num : 56
        return VStack(alignment: .leading, spacing: 0) {
            VStack(alignment: .leading, spacing: 10) {
                HStack(spacing: 12) { HomeMeta(text: metaLine(r)); HomeTagView(kind: k, text: txt) }
                ViewThatFits(in: .horizontal) {
                    HStack(alignment: .firstTextBaseline, spacing: 14) {
                        Text(t.cased(c.pre)).font(t.homeDisplay(preSize, w)).tracking(t.dTrack * preSize).fixedSize()
                        HomePlate(text: t.cased(c.num + (c.unit.isEmpty ? "" : " " + c.unit)), font: t.homeDisplay(numSize, w), tracking: t.numTrack * numSize).fixedSize()
                        heroTitleLine(r)
                    }
                    VStack(alignment: .leading, spacing: 6) {
                        HStack(alignment: .firstTextBaseline, spacing: 14) {
                            Text(t.cased(c.pre)).font(t.homeDisplay(preSize, w)).fixedSize()
                            HomePlate(text: t.cased(c.num + (c.unit.isEmpty ? "" : " " + c.unit)), font: t.homeDisplay(numSize, w), tracking: t.numTrack * numSize).fixedSize()
                        }
                        heroTitleLine(r)
                    }
                }
                .foregroundStyle(PN.C.text)
                .accessibilityElement(children: .combine)
                overlapLines(r)
                HStack(spacing: 12) {
                    let a = heroActions(r, st)
                    heroMain(a, height: 40)
                    heroSecond(a, height: 40)
                }
                .padding(.top, 4)
            }
            .padding(.horizontal, 32).padding(.top, 22).padding(.bottom, 24)
            .frame(maxWidth: .infinity, alignment: .leading)
            heavyRule
        }
    }

    func heroTitleLine(_ r: Ahead) -> some View {
        Button { openCall(r) } label: {
            Text(r.title).font(t.homeText(24, .bold)).foregroundStyle(PN.C.text).lineLimit(1)
        }
        .buttonStyle(.plain).help(L("home.openCall.help"))
    }

    /// The live call (HS row 2): the time on the call on the red plate, Show tips, the Meeting Sheet, End the call.
    /// What the live call's hero says (shared by every layout of Home).
    struct LiveInfo {
        var title: String, since: Date?, people: String, hasBrief: Bool, preparing: Bool, briefText: String
        var waiting: Bool, meta: String, counts: String
    }

    var liveInfo: LiveInfo {
        let ce = CallEngine.shared
        let req = ce.callRequest
        let title = ce.renamed ?? (req["title"] as? String) ?? status.project ?? L("app.name")
        let since = status.liveSince          // PB-130: a continued call counts from its current part
        let reg = regStore.registry
        let slug = (req["slug"] as? String) ?? status.slug ?? ""
        let project = reg.projects.first { $0.slug == slug }?.name ?? reg.workspaces.first { $0.name.lowercased() == slug.lowercased() }?.name ?? status.project ?? ""
        let people = Self.peopleLine(((req["participants"] as? [String]) ?? []).filter { !$0.isEmpty })
        let hasBrief = liveStore.liveHasBrief
        let preparing = runner.running && runner.joinsCurrentCall
        let failed = !preparing && !hasBrief && runner.joinsCurrentCall ? runner.failure : nil      // 2026-11-17 (owner)
        let briefText = preparing ? L("home.live.briefPreparing") : hasBrief ? L("home.brief.ready")
            : failed.map { L("home.live.prepFailed", ["why": $0]) } ?? L("home.live.noBrief")
        let waiting = status.state == "standby"
        let meta = [since.map { L("home.hero.started", ["t": Self.hhmm($0)]) } ?? "", project].filter { !$0.isEmpty }.joined(separator: " · ")
        let counts = status.lines > 0 ? " · " + L("home.live.counts", ["lines": "\(status.lines)", "tips": "\(status.tips)"]) : ""
        return LiveInfo(title: title, since: since, people: people, hasBrief: hasBrief, preparing: preparing, briefText: briefText,
                        waiting: waiting, meta: meta, counts: counts)
    }

    var liveHero: some View {
        let li = liveInfo
        let (title, since, people, hasBrief, preparing, briefText, waiting, meta, counts) =
            (li.title, li.since, li.people, li.hasBrief, li.preparing, li.briefText, li.waiting, li.meta, li.counts)
        return VStack(alignment: .leading, spacing: 14) {
            if !meta.isEmpty { HomeMeta(text: meta) }
            if let s = since, status.state == "recording" {
                countdownView(pre: L("home.hero.onCallFor"), num: "", unit: "", fill: PN.C.rec, ink: .white, timer: s)
            } else {
                countdownView(pre: L("home.hero.onCall"), num: waiting ? L("menubar.status.waiting") : L("home.live"), unit: "", fill: PN.C.rec, ink: .white)
            }
            heroTitle(title, help: L("menubar.showTips")) { app.showTips() }
            if !people.isEmpty { Text(L("home.hero.people", ["people": people])).font(t.homeText(15)).foregroundStyle(PN.C.text2) }
            HomeTagView(kind: hasBrief || preparing ? .ready : .notReady, text: waiting ? L("menubar.status.waiting") : L("home.hero.listening"), big: true, sub: "· " + briefText + counts)
            HStack(spacing: 12) {
                heroPrimary(L("menubar.showTips")) { app.showTips() }.keyboardShortcut(.defaultAction)
                if !preparing {
                    Button(hasBrief ? L("home.hero.openSheet") : L("bb.prepareNow")) { hasBrief ? openReadySheet() : openLiveSheet() }
                    .buttonStyle(PNOutlineButtonStyle(height: 48)).fixedSize()
                }
                HomeLink(L("home.hero.endCall"), size: 15, color: PN.C.recText) { endCall() }
                .padding(.leading, 8)
            }
            .padding(.top, 4)
        }
    }

    /// The rest of today and tomorrow, next to the hero (HM aside): time, title, state; See the whole week opens Coming up.
    var laterAside: some View {
        let ld = laterData
        let (rest, today, tomorrow) = (ld.rest, ld.today, ld.tomorrow)
        return VStack(alignment: .leading, spacing: 0) {
            if today.isEmpty && tomorrow.isEmpty {
                asideHead(L("home.laterToday"), notReady: 0, top: 0)
                Text(L("home.later.empty")).font(t.homeText(14)).foregroundStyle(PN.C.text3).padding(.vertical, 10)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .overlay(alignment: .top) { Rectangle().fill(PN.C.rule).frame(height: 1) }
            }
            if !today.isEmpty {
                asideHead(L("home.laterToday"), notReady: ld.notReady, top: 0)
                ForEach(today.prefix(4)) { r in asideRow(r) }
            }
            if !tomorrow.isEmpty {
                asideHead(L("home.tomorrowHead"), notReady: 0, top: today.isEmpty ? 0 : 22)
                ForEach(tomorrow.prefix(3)) { r in asideRow(r) }
            }
            if !rest.isEmpty {
                HomeLink(L("home.seeWeek")) { showAllCalls = true }.padding(.top, 14)
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel(L("home.laterToday"))
    }

    func asideHead(_ title: String, notReady: Int, top: CGFloat) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Text(title).pnSection().foregroundStyle(PN.C.text).accessibilityAddTraits(.isHeader)
            if notReady > 0 {
                Text(L("home.nNotReady", ["n": "\(notReady)"])).font(t.homeMono(11, .semibold)).foregroundStyle(PN.C.notreadyText)
                    .padding(.horizontal, t.nrBg == nil ? 0 : 5).background(PN.C.notreadyPlate)
            }
        }
        .padding(.top, top).padding(.bottom, 8)
    }

    func asideRow(_ r: Ahead) -> some View {
        let st = state(of: r)
        let (k, txt) = tag(r, st)
        return Button { openCall(r) } label: {
            HStack(spacing: 10) {
                Text(Self.hhmm(r.start)).font(t.homeMono(13, .semibold)).foregroundStyle(PN.C.text).frame(width: 50, alignment: .leading)
                Text(r.title).font(t.homeText(15, .semibold)).foregroundStyle(PN.C.text).lineLimit(1).frame(maxWidth: .infinity, alignment: .leading)
                HomeQuietTag(kind: k, text: txt)      // theme pass (19.11): quiet marks with a sign, the hero keeps the loud one
            }
            .padding(.vertical, 10)
            .overlay(alignment: .top) { Rectangle().fill(PN.C.rule).frame(height: 1) }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain).help(L("home.openCall.help"))
        .contextMenu { callMenuItems(r, st) }
    }

    /// Nothing else today (HS row 3): a call can start without a calendar event.
    var emptyHero: some View {
        let sync = cal.lastSync.map { L("home.empty.synced", ["t": Self.hhmm($0)]) } ?? ""
        return VStack(alignment: .leading, spacing: 0) {
            VStack(alignment: .leading, spacing: 14) {
                HomeMeta(text: [todayLine, sync].filter { !$0.isEmpty }.joined(separator: " · "))
                HStack(alignment: .firstTextBaseline, spacing: 0) {
                    HomePlate(text: t.cased(L("home.empty.clear")), font: t.homeDisplay(t.bigNum, t.heroWeight), tracking: t.numTrack * t.bigNum)
                    Text(" " + t.cased(L("home.empty.until"))).font(t.homeDisplay(t.bigNum, t.heroWeight)).tracking(t.numTrack * t.bigNum)
                }
                .foregroundStyle(PN.C.text).lineLimit(1).minimumScaleFactor(0.4)
                Text(L("home.empty.body")).font(t.homeText(17)).foregroundStyle(PN.C.text2).frame(maxWidth: 720, alignment: .leading)
                    .fixedSize(horizontal: false, vertical: true)
                HStack(spacing: 12) {
                    heroPrimary(L("home.startCallNow"), glyph: "⌘N") { StartCallWindow.startNow(delegate: app) }
                    Button(L("home.planCall")) { StartCallWindow.show(delegate: app, planOnly: true) }.buttonStyle(PNOutlineButtonStyle(height: 48)).fixedSize()
                    HomeLink(L("home.empty.transcribe"), size: 15) { TranscribeWindow.show() }.padding(.leading, 8)
                }
                .padding(.top, 4)
                emptyWhy
            }
            .padding(.horizontal, 32).padding(.top, 32).padding(.bottom, 34)
            .frame(maxWidth: .infinity, alignment: .leading)
            heavyRule
        }
    }

    /// PB-209: under "Clear until tomorrow": the concrete calendar cause with its button, or, when the connection is fine,
    /// which accounts are read (a sync that has not arrived, a Google account without Calendars switched on).
    @ViewBuilder var emptyWhy: some View {
        if !demo {
            if let c = cal.emptyCause {
                HStack(alignment: .firstTextBaseline, spacing: 12) {
                    Text(L(CalendarEmpty.textKey(c))).font(t.homeText(14)).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true)
                    Button(L(CalendarEmpty.buttonKey(c))) { cal.fix(c) }.buttonStyle(.pnSecondary).fixedSize()
                }.padding(.top, 14)
            } else if !cal.calendars.isEmpty {
                let ticked = cal.calendars.filter { !cal.excluded.contains($0.calendarIdentifier) }
                let accounts = Set(ticked.map { $0.source.title }).sorted().joined(separator: ", ")
                HStack(alignment: .firstTextBaseline, spacing: 12) {
                    Text(L("cal.empty.reading", ["n": "\(ticked.count)", "total": "\(cal.calendars.count)", "accounts": accounts])).font(t.homeText(13)).foregroundStyle(PN.C.text3)
                        .fixedSize(horizontal: false, vertical: true)
                    CalendarRefreshButton(place: "home-empty")      // the same button as Coming up (it logs the refresh itself)
                    if ticked.count < cal.calendars.count { HomeLink(L(CalendarEmpty.buttonKey(.allOff)), size: 13) { cal.fix(.allOff) } }
                    HomeLink(L("cal.openInternetAccounts"), size: 13) { CalendarService.openInternetAccounts() }
                }.padding(.top, 14)
            }
        }
    }

    /// No calendar (HS row 4): see your day here, connect a calendar or plan by hand; calls planned by hand on the right.
    var noCalendar: some View {
        let planned = upnext.visible.sorted { $0.callDate < $1.callDate }
        let left = VStack(alignment: .leading, spacing: 14) {
            HomeMeta(text: todayLine + " · " + L("home.nocal.meta"))
            Text(t.cased(L("home.seeDay.title"))).font(t.homeDisplay(t.bigNum, t.heroWeight)).tracking(t.numTrack * t.bigNum)
                .foregroundStyle(PN.C.text).lineLimit(2).minimumScaleFactor(0.5)
            // PB-209: the concrete cause and its button; the generic text when macOS gives no cause
            // (not asked yet is the normal first state: it keeps the generic text and "Connect calendar")
            let cause = demo ? nil : cal.emptyCause.flatMap { $0 == .notAsked ? nil : $0 }
            Text(cause.map { L(CalendarEmpty.textKey($0)) } ?? L("home.seeDay.body")).font(t.homeText(17)).foregroundStyle(PN.C.text2).frame(maxWidth: 640, alignment: .leading)
                .fixedSize(horizontal: false, vertical: true)
            HStack(spacing: 12) {
                heroPrimary(cause.map { L(CalendarEmpty.buttonKey($0)) } ?? L("home.connectCalendar"), glyph: "") { if let c = cause { cal.fix(c) } else { cal.connect() } }
                Button(L("home.planByHand")) { StartCallWindow.show(delegate: app, planOnly: true) }.buttonStyle(PNOutlineButtonStyle(height: 48)).fixedSize()
            }
            .padding(.top, 4)
        }
        let right = VStack(alignment: .leading, spacing: 0) {
            Text(L("home.planned")).pnSection().foregroundStyle(PN.C.text).padding(.bottom, 8).accessibilityAddTraits(.isHeader)
            ForEach(planned, id: \.id) { m in
                let r = Ahead(id: m.id.uuidString, event: nil, model: m, start: m.callDate)
                plannedRow(r)
            }
            Text(L("home.planned.note")).font(t.homeText(13)).foregroundStyle(PN.C.text3).padding(.top, 10)
                .frame(maxWidth: .infinity, alignment: .leading)
                .overlay(alignment: .top) { Rectangle().fill(PN.C.rule).frame(height: 1) }
        }
        return VStack(spacing: 0) {
            ViewThatFits(in: .horizontal) {
                HStack(alignment: .top, spacing: 40) { left.frame(minWidth: 420, maxWidth: .infinity, alignment: .leading); right.frame(width: 430) }
                VStack(alignment: .leading, spacing: 28) { left; right }
            }
            .padding(.horizontal, 32).padding(.top, 32).padding(.bottom, 34)
            heavyRule
        }
    }

    func plannedRow(_ r: Ahead) -> some View {
        let st = state(of: r)
        let (k, txt) = tag(r, st)
        let f = DateFormatter(); f.locale = Locale(identifier: L10n.lang == "uk" ? "uk_UA" : "en_US"); f.dateFormat = ShotDemo.isToday(r.start) ? "HH:mm" : "EEE HH:mm"
        return Button { openCall(r) } label: {
            HStack(spacing: 10) {
                Text(f.string(from: r.start)).font(t.homeMono(13, .semibold)).foregroundStyle(PN.C.text).frame(width: 86, alignment: .leading)
                Text(r.title).font(t.homeText(15, .semibold)).foregroundStyle(PN.C.text).lineLimit(1).frame(maxWidth: .infinity, alignment: .leading)
                HomeTagView(kind: k, text: txt)
            }
            .padding(.vertical, 10)
            .overlay(alignment: .top) { Rectangle().fill(PN.C.rule).frame(height: 1) }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain).contextMenu { callMenuItems(r, st) }
    }

    /// First launch (HS row 5): welcome, what Pacenote does, three steps; Recent calls and This week stay hidden.
    var welcome: some View {
        let notion = SettingsWindow.model.notionConnected
        let done = [aiReady, calendarOn, notion]
        let firstOpen = done.firstIndex(of: false)
        let left = VStack(alignment: .leading, spacing: 14) {
            HomeMeta(text: L("home.first.meta"))
            // two lines, as on the board: the words, then the name on the plate
            VStack(alignment: .leading, spacing: 4) {
                Text(t.cased(L("home.welcome.pre"))).font(t.homeDisplay(t.bigNum, t.heroWeight)).tracking(t.numTrack * t.bigNum)
                HomePlate(text: t.cased(L("app.name")), font: t.homeDisplay(t.bigNum, t.heroWeight), tracking: t.numTrack * t.bigNum)
            }
            .foregroundStyle(PN.C.text).lineLimit(1).minimumScaleFactor(0.4)
            Text(L("home.welcome.body")).font(t.homeText(17)).foregroundStyle(PN.C.text2).frame(maxWidth: 560, alignment: .leading)
                .fixedSize(horizontal: false, vertical: true)
            // Theme pass (19.11): a call that starts right now gets a button, not a link
            VStack(alignment: .leading, spacing: 10) {
                Text(L("home.welcome.anyway")).font(t.homeText(17, .semibold)).foregroundStyle(PN.C.text)
                Button { StartCallWindow.startNow(delegate: app) } label: {
                    HStack(spacing: 8) { Image(systemName: "play").font(.system(size: 10, weight: .bold)); Text(L("home.startCallNow")) }
                }
                .buttonStyle(PNOutlineButtonStyle(height: 40)).fixedSize()
                Text(L("home.welcome.anywayHelp")).font(t.homeText(14)).foregroundStyle(PN.C.text3).frame(maxWidth: 520, alignment: .leading)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .padding(.top, 16)
            .overlay(alignment: .top) { Rectangle().fill(PN.C.ruleStrong).frame(height: 2) }
            .padding(.top, 6)
        }
        let right = VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .firstTextBaseline) {
                Text(L("home.steps.title")).pnSection().foregroundStyle(PN.C.text).accessibilityAddTraits(.isHeader)
                Spacer()
                Text(L("home.steps.nOf", ["n": "\(done.filter { $0 }.count)"])).font(t.homeMono(11)).foregroundStyle(PN.C.text3)
            }
            .padding(.top, 10).padding(.bottom, 8)
            .overlay(alignment: .top) { Rectangle().fill(PN.C.ruleStrong).frame(height: t.ruleHeavy) }
            step(1, L("home.steps.claude"), L("home.steps.claude.sub"), done: done[0], main: firstOpen == 0) { SettingsWindow.show(tab: "ai") }
            step(2, L("home.steps.calendar"), L("home.steps.calendar.sub"), done: done[1], main: firstOpen == 1) { cal.connect() }
            step(3, L("home.steps.notion"), L("home.steps.notion.sub"), done: done[2], main: firstOpen == 2) { SettingsWindow.show(tab: "notion") }
        }
        return ViewThatFits(in: .horizontal) {
            HStack(alignment: .top, spacing: 48) { left.frame(minWidth: 380, maxWidth: .infinity, alignment: .leading); right.frame(width: 560) }
            VStack(alignment: .leading, spacing: 28) { left; right }
        }
        .padding(.horizontal, 32).padding(.top, 32).padding(.bottom, 34)
    }

    func step(_ n: Int, _ title: String, _ sub: String, done: Bool, main: Bool, run: @escaping () -> Void) -> some View {
        HStack(spacing: 14) {
            Text(done ? "✓" : "\(n)").font(t.homeDisplay(17, .heavy))
                .foregroundStyle(done ? Color(pnHex: t.dark ? t.bg : t.ink) : (main ? PN.C.text : PN.C.text2))
                .frame(width: 32, height: 32)
                .background(done ? PN.C.ready : Color.clear, in: RoundedRectangle(cornerRadius: t.statusSquare ? 0 : 16))
                .overlay(RoundedRectangle(cornerRadius: t.statusSquare ? 0 : 16).strokeBorder(done ? PN.C.ready : (main ? PN.C.ruleStrong : PN.C.field), lineWidth: 1.5))
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 1) {
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Text(title).font(t.homeText(17, .semibold)).foregroundStyle(PN.C.text)
                    if main && n == 1 {       // theme pass (19.11): the one step needed for briefs and tips
                        Text(t.caps ? L("home.steps.startHere").uppercased() : L("home.steps.startHere"))
                            .font(t.homeMono(11, .semibold)).tracking(t.style == .classic ? 0 : t.lblTrack * 11).foregroundStyle(PN.C.text)
                    }
                }
                Text(sub).font(t.homeText(14)).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: 8)
            if done { Text(t.caps ? L("home.steps.done").uppercased() : L("home.steps.done")).font(t.homeMono(12, .semibold)).foregroundStyle(PN.C.readyText) }
            else if main { Button(n == 1 ? L("home.hero.connectAI") : L("home.finish.connect"), action: run).buttonStyle(.pnPrimary).fixedSize() }
            else { Button(L("home.finish.connect"), action: run).buttonStyle(PNOutlineButtonStyle()).fixedSize() }
        }
        .padding(.vertical, 14).padding(.horizontal, main ? 14 : 0)
        .background(main ? PN.C.focus : Color.clear)
        .overlay { if main { Rectangle().strokeBorder(PN.C.ruleStrong, lineWidth: 2) } }
        .overlay(alignment: .top) { if !main { Rectangle().fill(PN.C.rule).frame(height: 1) } }
        .padding(.vertical, main ? 4 : 0)
        .accessibilityElement(children: .combine)
    }

    // MARK: Coming up (HB row 3): every call of today and tomorrow on a line, then the full list

    var comingUp: some View {
        let first = nextCall?.id
        let rest = ahead.filter { $0.id != first }
        let near = rest.filter { ShotDemo.isToday($0.start) || ShotDemo.isTomorrow($0.start) || $0.start < now }
        return VStack(alignment: .leading, spacing: 14) {
            HStack(spacing: 12) {
                Text(L("home.comingUp")).pnSection().foregroundStyle(PN.C.text).accessibilityAddTraits(.isHeader)
                if !hiddenNow.isEmpty {
                    Text(L("home.hiddenUndo", ["n": "\(hiddenNow.count)"])).font(t.homeText(13)).foregroundStyle(PN.C.text3)
                    HomeLink(L("ntask.undo"), size: 13) { undoHide() }
                }
                Spacer()
                if cal.access == .granted {
                    HomeLink(L("home.calendars")) { pickCalendars = true }
                        .popover(isPresented: $pickCalendars, arrowEdge: .bottom) { CalendarPicker() }
                }
                Button(L("ntask.showLess")) { showAllCalls = false }.buttonStyle(PNOutlineButtonStyle(height: 28)).fixedSize()
            }
            if near.isEmpty {
                Text(L("home.later.empty")).font(t.homeText(14)).foregroundStyle(PN.C.text3)
            } else {
                timeline(near)
            }
            if !rest.isEmpty {
                VStack(spacing: 0) {
                    ForEach(Array(rest.enumerated()), id: \.element.id) { i, r in listRow(r, first: i == 0) }
                }
                .padding(.horizontal, 16).padding(.vertical, 4)
                .background(PN.C.surface2)
            }
        }
        .padding(.horizontal, 32).padding(.top, 18).padding(.bottom, 28)
        .overlay(alignment: .bottom) { Rectangle().fill(PN.C.rule).frame(height: 1) }
    }

    func timeline(_ rows: [Ahead]) -> some View {
        let firstTomorrow = rows.firstIndex { ShotDemo.isTomorrow($0.start) }
        return ScrollView(.horizontal, showsIndicators: false) {
            HStack(alignment: .top, spacing: 0) {
                ForEach(Array(rows.enumerated()), id: \.element.id) { i, r in
                    if i == firstTomorrow {
                        VStack(alignment: .leading, spacing: 6) {
                            ZStack(alignment: .leading) {
                                Rectangle().fill(PN.C.rule).frame(height: 2)
                                Rectangle().fill(PN.C.accent).frame(width: 2, height: 14)
                            }
                            .frame(height: 14)
                            Text(L("home.tomorrowCaps")).font(t.homeMono(11, .semibold)).foregroundStyle(PN.C.accent)
                        }
                        .frame(width: 110, alignment: .leading)
                    }
                    node(r)
                }
            }
            .padding(.bottom, 4)
        }
        .accessibilityLabel(L("home.comingUp"))
    }

    func node(_ r: Ahead) -> some View {
        let st = state(of: r)
        let (k, _) = tag(r, st)
        let proj = r.model.map { $0.target.isEmpty ? "" : $0.targetName } ?? ""
        return VStack(alignment: .leading, spacing: 6) {
            ZStack(alignment: .leading) {
                Rectangle().fill(PN.C.rule).frame(height: 2)
                HomeDot(color: k.dot(t), size: 12)
            }
            .frame(height: 14)
            Text([Self.hhmm(r.start), proj].filter { !$0.isEmpty }.joined(separator: " · "))
                .font(t.homeMono(11, .semibold)).foregroundStyle(k.text(t))
                .padding(.horizontal, k.plate(t) == nil ? 0 : 5).background(k.plate(t) ?? .clear).lineLimit(1)
            Button { openCall(r) } label: {
                Text(r.title).font(t.homeText(15, .semibold)).foregroundStyle(PN.C.text).lineLimit(2).multilineTextAlignment(.leading)
            }
            .buttonStyle(.plain).help(L("home.openCall.help"))
        }
        .frame(width: 210, alignment: .leading)
        .padding(.trailing, 16)
        .contextMenu { callMenuItems(r, st) }
    }

    func callMenu(_ r: Ahead, _ st: CallState) -> some View {
        Menu { callMenuItems(r, st) } label: { Image(systemName: "ellipsis").foregroundStyle(PN.C.text2) }
            .menuStyle(.borderlessButton).menuIndicator(.hidden).fixedSize()
            .accessibilityLabel(L("home.more"))
    }

    /// "…": Get ready or Prepare again, Not my call (no Start here: a call starts from its card or its page).
    @ViewBuilder func callMenuItems(_ r: Ahead, _ st: CallState) -> some View {
        if st == .ready { Button(L("talk.prepareAgain")) { prepare(r) } }
        else if st == .notReady || st == .failed { Button(L("home.getReady")) { prepare(r) } }
        if st == .queued, let m = r.model { Button(L("common.cancel")) { upnext.unqueue(m) } }
        if st == .preparing { Button(L("common.cancel")) { runner.cancel() } }
        Divider()
        if let e = r.event { Button(L("home.notMine")) { hide(e.id) } }
        else { Button(L("home.removeUpNext")) { if let m = r.model { upnext.remove(m) } } }
    }

    /// The full list of Coming up: when, the title with its project and people, the state, the "…" menu.
    func listRow(_ r: Ahead, first: Bool) -> some View {
        let st = state(of: r)
        let (k, txt) = tag(r, st)
        let f = DateFormatter(); f.locale = Locale(identifier: L10n.lang == "uk" ? "uk_UA" : "en_US")
        f.dateFormat = "EEE HH:mm"
        let when = ShotDemo.isToday(r.start) ? L("home.today") + " " + Self.hhmm(r.start) : f.string(from: r.start)
        let m = r.model
        let people = (r.event?.attendees ?? m?.participants ?? []).prefix(3).joined(separator: ", ")
        let over = overlaps(r, ahead).first.map { L("home.check.overlaps", ["title": $0.title]) } ?? ""
        let sub = [m.map { $0.target.isEmpty ? "" : $0.targetName } ?? "", people, over].filter { !$0.isEmpty }.joined(separator: " · ")
        return HStack(alignment: .center, spacing: 12) {
            Text(when).font(t.homeMono(12, .semibold)).foregroundStyle(PN.C.text3).frame(width: 130, alignment: .leading)
            VStack(alignment: .leading, spacing: 1) {
                Button { openCall(r) } label: { Text(r.title).font(t.homeText(15, .semibold)).foregroundStyle(PN.C.text).lineLimit(1) }.buttonStyle(.plain)
                if !sub.isEmpty { Text(sub).font(t.homeText(12)).foregroundStyle(PN.C.text3).lineLimit(1) }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            HomeTagView(kind: k, text: txt)
            callMenu(r, st)
        }
        .padding(.vertical, 9)
        .overlay(alignment: .top) { Rectangle().fill(first ? Color.clear : PN.C.rule).frame(height: 1) }
        .contentShape(Rectangle())
        .contextMenu { callMenuItems(r, st) }
    }

    func hide(_ id: String) {
        cal.hidden.insert(id)
        hiddenNow.append(id)
    }

    func undoHide() {
        guard let id = hiddenNow.popLast() else { return }
        _ = cal.hidden.remove(id)
    }

    // MARK: Recent calls and This week (HM): two columns, one under the other in a narrow window

    var lower: some View {
        ViewThatFits(in: .horizontal) {
            HStack(alignment: .top, spacing: 40) {
                recentCalls.frame(minWidth: 360, maxWidth: .infinity, alignment: .topLeading)
                thisWeek.frame(minWidth: 360, maxWidth: .infinity, alignment: .topLeading)
            }
            VStack(alignment: .leading, spacing: 30) { recentCalls; thisWeek }
        }
        .padding(.horizontal, 32).padding(.top, 26).padding(.bottom, 34)
    }

    /// The data of Recent calls (shared by every layout of Home): the projects to filter by, the filter, the rows.
    struct RecentData {
        var projects: [Project]
        var filter: TeamCalendar.Filter
        var rows: [TeamCalendar.Either<CallHistory.Record, HomeTeamStore.Call>]
    }

    var recentData: RecentData {
        let projects = CallFilter.projects(in: history.visible)
        // A remembered project that is not among these calls (archived, another Mac) shows as All projects, so it
        // must not filter either: the list would be empty under "All projects".
        let project = projects.contains { $0.root == filterProject } ? filterProject : ""
        let org = acct.me?.org(filterOrg) != nil ? filterOrg : ""
        let f = callFilter
        let rs = TeamCalendar.recent(mine: Array(CallFilter.apply(history.visible, org: org, project: project).prefix(5)),
                                     team: homeTeam.calls, filter: f, limit: 5, mineDate: { $0.start }, teamDate: { $0.item.start })
        return RecentData(projects: projects, filter: f, rows: rs)
    }

    /// PB-163: calls missed in the last 2 days, at most 3, shown at the top of Recent calls (All past calls lists all of them).
    var recentMissed: [StartCallModel] {
        Array(upnext.missed.filter { $0.callDate > ShotDemo.now.addingTimeInterval(-2 * 86400) }.prefix(3))
    }

    var recentCalls: some View {
        let rd = recentData
        let (projects, f, rs) = (rd.projects, rd.filter, rd.rows)
        return VStack(alignment: .leading, spacing: 0) {
            if f.showsTeam { HomeTeamCalendar(rows: homeTeam.shared, failed: homeTeam.loadFailed, loaded: homeTeam.loaded).padding(.bottom, 24) }      // PB-115
            HStack(spacing: 14) {
                Text(L("home.recentCalls")).pnSection().foregroundStyle(PN.C.text).accessibilityAddTraits(.isHeader)
                Spacer(minLength: 8)
                if TeamStore.visible {      // PB-115 (SX1): only a team lead or C-level has a team to show
                    PNSegmented(selection: Binding(get: { f }, set: { callFilterRaw = $0.rawValue }), options: [
                        (TeamCalendar.Filter.mine, L("teamcal.filter.mine")),
                        (TeamCalendar.Filter.team, L("teamcal.filter.team")),
                        (TeamCalendar.Filter.all, L("teamcal.filter.all"))
                    ]).labelsHidden().fixedSize().accessibilityLabel(L("teamcal.filter"))
                }
                if projects.count > 1 && f.showsMine {
                    Menu {
                        Button(L("proj.filter.all")) { filterProject = "" }
                        Divider()
                        ForEach(projects, id: \.root) { p in Button(CallFilter.label(p)) { filterProject = p.root } }
                    } label: {
                        HomeField(text: filterProject.isEmpty ? L("proj.filter.all") : (projects.first { $0.root == filterProject }.map(CallFilter.label) ?? L("proj.filter.all")), height: 28)
                    }
                    .menuStyle(.button).buttonStyle(.plain).menuIndicator(.hidden).fixedSize().help(L("proj.filter.help"))
                }
                if !history.visible.isEmpty { HomeLink(L("home.allPast")) { nav.open(.pastCalls) } }
            }
            .padding(.bottom, 8)
            let missedRows = f.showsMine ? recentMissed : []      // PB-163
            ForEach(missedRows, id: \.id) { m in MissedCallRow(m: m) }
            if rs.isEmpty && missedRows.isEmpty {
                Text(L("home.recent.empty")).font(t.homeText(14)).foregroundStyle(PN.C.text3).padding(.vertical, 10)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .overlay(alignment: .top) { Rectangle().fill(PN.C.rule).frame(height: 1) }
            }
            ForEach(Array(rs.enumerated()), id: \.offset) { _, row in
                switch row {
                case .left(let r): HomeRecentRow(r: r) { history.hide(r) }
                case .right(let c): HomeTeamCallRow(c: c)
                }
            }
        }
    }

    /// This week (HM): calls, hours on calls and prepared calls as three numbers, then AI spend this month,
    /// the account limits and the calls not transcribed yet.
    /// The numbers of This week (shared by every layout of Home).
    struct WeekData {
        var calls: Int, hoursText: String, prepared: Int
        var spendLine: String, limits: String, notTranscribed: [CallHistory.Record]
    }

    var weekData: WeekData {
        let recs = CallStats.calls(from: CallStats.weekStart(now), to: now.addingTimeInterval(1))
        let tot = CallStats.totals(recs)
        let mins = Int(tot.minutes.rounded())
        let cfg = cfgStore.config
        let spent = liveStore.monthSpent
        let limits = AIStatusModel.shared.rows.filter { $0.usage.contains("%") && $0.usage.count <= 24 }.map { $0.name + " " + $0.usage }.joined(separator: " · ")
        return WeekData(calls: tot.calls, hoursText: String(format: "%d:%02d", mins / 60, mins % 60), prepared: tot.prepared,
                        spendLine: L("home.week.preparedOf", ["x": String(format: "$%.2f", spent), "y": String(format: "$%.0f", cfg.budget.monthlyHardUSD)]),
                        limits: limits, notTranscribed: history.visible.filter { ($0.lines ?? 1) == 0 })
    }

    /// The calls ahead split for the "later" list: today, tomorrow, and how many of today's are not ready (shared).
    // PB-77: the actions of the live card, one place for both layouts (a layout only says where the button is).
    /// The ready Meeting Sheet of the running call, the button of its card once `hasBrief` is true.
    func openReadySheet() { if let e = LivePrep.openReady() { note = e } }

    /// The Meeting Sheet in live mode (0.10.1, A4); 0.19.0 (S4) counts it.
    func openLiveSheet() {
        AnalyticsTracker.shared.action("prepare_again", scr: "home", o: AnalyticsTracker.shared.callOrg)
        if let e = LivePrep.openSheet() { note = e }
    }

    /// End the call: asks first, in this window (0.26.0).
    func endCall() {
        AnalyticsTracker.shared.action("end_call", scr: "home", o: AnalyticsTracker.shared.callOrg)
        app.askEndCall(from: .window)
    }

    /// A new call now (the header's New call, Command-N) and a call planned for later.
    func newCallNow() { StartCallWindow.startNow(delegate: app) }
    func planCall() { StartCallWindow.show(delegate: app, planOnly: true) }

    struct LaterData { var rest: [Ahead], today: [Ahead], tomorrow: [Ahead], notReady: Int }

    var laterData: LaterData {
        let first = nextCall?.id
        let rest = ahead.filter { $0.id != first }
        let today = rest.filter { ShotDemo.isToday($0.start) }
        let tomorrow = rest.filter { ShotDemo.isTomorrow($0.start) }
        return LaterData(rest: rest, today: today, tomorrow: tomorrow,
                         notReady: today.filter { [.notReady, .failed, .noBrief].contains(state(of: $0)) }.count)
    }

    var thisWeek: some View {
        let w = weekData
        let (spent, limits, notTr) = (w.spendLine, w.limits, w.notTranscribed)
        let stats: [(String, String)] = [("\(w.calls)", L("home.week.calls")), (w.hoursText, L("home.week.hoursOnCalls")),
                                         ("\(w.prepared)/\(w.calls)", L("home.week.prepared"))]
        return VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 14) {
                Text(L("home.week")).pnSection().foregroundStyle(PN.C.text).accessibilityAddTraits(.isHeader)
                Spacer()
                HomeLink(L("home.week.detailsTitle")) { nav.open(.stats) }
            }
            .padding(.bottom, 8)
            HStack(alignment: .top, spacing: 0) {
                ForEach(stats, id: \.1) { s in
                    VStack(alignment: .leading, spacing: 6) {
                        Text(s.0).font(t.homeDisplay(t.numSize(t.style == .classic ? 44 : 60), t.heroWeight)).tracking(t.numTrack * 60)
                            .foregroundStyle(PN.C.text).lineLimit(1).minimumScaleFactor(0.5)
                        Text(t.caps ? s.1.uppercased() : s.1).font(t.homeMono(12, t.labelWeight)).foregroundStyle(PN.C.text3)
                    }
                    .padding(.vertical, 14).padding(.trailing, 12)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .accessibilityElement(children: .combine)
                }
            }
            .overlay(alignment: .top) { Rectangle().fill(PN.C.rule).frame(height: 1) }
            HomeFactRow(key: L("home.week.spend")) {
                Text(spent)
                    .font(t.homeMono(13, .semibold)).foregroundStyle(PN.C.text)
            }
            if !limits.isEmpty {
                HomeFactRow(key: L("home.week.limits")) { Text(limits).font(t.homeMono(13, .semibold)).foregroundStyle(PN.C.text).lineLimit(1) }
            }
            if let first = notTr.first {
                HomeFactRow(key: L("home.week.notTranscribed")) {
                    HomeLink(L(notTr.count == 1 ? "home.week.notTranscribed.one" : "home.week.notTranscribed.many", ["n": "\(notTr.count)"])) {
                        CallPageWindow.show(file: first.file)
                    }
                }
            }
        }
    }

    // MARK: actions

    /// The call's page (0.9.0 phase 2): Setup, Brief, Tasks, Earlier calls; any upcoming call starts from there.
    func openCall(_ r: Ahead, tab: String? = nil) { UpcomingPages.open(model(for: r), tab: tab) }

    /// The Up next call behind a row; for a calendar event one is made (set up like the last call of its series).
    func model(for r: Ahead) -> StartCallModel {
        if let m = r.model { return m }
        if let e = r.event, let m = upnext.items.first(where: { e.has($0.calEventID) }) { return m }    // saved since the row was made
        let m = StartCallModel()
        if let e = r.event { m.applyEvent(e) }       // also adopts a preparation not used yet
        return m
    }

    /// Asks first: the project or workspace and what matters on this call (the call form in Prepare mode).
    /// 0.10.0 (Meeting Sheet, phase 4): a call with its project known opens Quick or Expert at once.
    func prepare(_ r: Ahead) {
        let m = model(for: r)
        StartCallWindow.getReady(m)      // A1: no old Prepare form, a call without a project opens Expert step 1
    }

    func start(_ r: Ahead) {
        let m = model(for: r)
        m.useDefaultTargetIfEmpty()     // 0.9.0 (owner): no project chosen: the app's own live folder
        m.startFrom = "home"            // PB-89: call_started.from
        if live {
            upnext.save(m)
            app.confirmSwitch(to: m, on: HomeWindow.window)
        } else {
            app.launchAsync(m) { e in if let e { note = e } }     // PB-99: Starting... at once, the slow part off the main thread
        }
    }

    static func hm(_ m: Double) -> String {
        let t = Int(m.rounded())
        return t >= 60 ? L("home.hm", ["h": "\(t / 60)", "m": "\(t % 60)"]) : L("home.m", ["m": "\(t)"])
    }

    static func relativeText(_ d: Date, now: Date) -> String {
        let m = Int((d.timeIntervalSince(now) / 60).rounded())
        if m <= 0 { return "" }
        if m < 90 { return L("home.inMin", ["n": "\(m)"]) }
        if ShotDemo.isTomorrow(d) { return L("home.tomorrow") }
        return ""
    }
}

/// 0.9.0: a Recent calls card. Click: the call page. Right-click: what the old Recent row menu had.
struct RecentCard: View {
    let r: CallHistory.Record
    let aiReady: Bool
    var onHide: () -> Void
    @ObservedObject private var outcomes = OutcomeCache.shared
    @State private var hover = false

    var body: some View {
        let o = OutcomeCache.shared.outcome(r.file)
        let sentence = Self.summary(r.file)
        let transcribed = (r.lines ?? 1) > 0
        let st: CallState = transcribed ? .recorded : .notTranscribed
        let counts = Self.counts(o)
        let series = CallPageView.series(of: r).count
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 6) {
                Circle().fill(st.dot).frame(width: 7, height: 7).accessibilityHidden(true)
                Text(Self.when(r)).font(PN.Font.caption).foregroundStyle(PN.C.text3).lineLimit(1)
                Spacer(minLength: 0)
                if let src = r.source {
                    Text(L(src == "link" ? "tr.mark.link" : "tr.mark.file")).font(PN.sys(10, .bold)).foregroundStyle(PN.C.text2)
                        .padding(.horizontal, 4).padding(.vertical, 1).background(PN.C.surface2, in: RoundedRectangle(cornerRadius: PN.r(4)))
                }
            }
            Text(r.title).font(PN.Font.body.weight(.semibold)).foregroundStyle(PN.C.text).lineLimit(2)
            if !transcribed {
                Text(L("home.state.notTranscribed")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
            } else if let s = sentence {
                Text(s).font(PN.Font.caption).foregroundStyle(PN.C.text2).lineLimit(3).fixedSize(horizontal: false, vertical: true)
            } else if aiReady {
                Text(L("home.noNotes")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
            } else {
                Text(L("home.transcriptSaved")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                Button(L("home.noNotes.connect")) { SettingsWindow.show(tab: "ai") }.buttonStyle(.plain).font(PN.Font.caption).foregroundStyle(PN.C.accent)
            }
            Spacer(minLength: 0)
            if !counts.isEmpty { Text(counts).font(PN.Font.caption.weight(.medium)).foregroundStyle(PN.C.text3) }
        }
        .padding(14)
        .frame(maxWidth: .infinity, minHeight: 130, alignment: .topLeading)
        .background(PN.C.surface, in: RoundedRectangle(cornerRadius: PN.Radius.m))
        .overlay(RoundedRectangle(cornerRadius: PN.Radius.m).stroke(PN.C.accent.opacity(hover ? 0.35 : 0), lineWidth: 1))
        .contentShape(Rectangle())
        .onHover { hover = $0 }
        .onTapGesture { CallPageWindow.show(file: r.file) }
        .contextMenu {
            if let u = r.notionURL.flatMap({ URL(string: $0) }) { Button(L("home.recent.notion")) { NSWorkspace.shared.open(u) } }
            Button(L("home.recent.transcript")) { TranscriptWindow.show(file: r.file) }
            Button(L("call.page.followup")) { FollowUpWindow.show(file: r.file) }
            if series > 1 { Button(L("call.page.series", ["n": "\(series)"])) { SeriesWindow.show(record: r) } }
            Button(L("home.recent.finder")) { NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: r.file)]) }
            Button(L("reassign.menu")) { ReassignPanel.show(file: r.file) }      // 0.10.1 (A3)
            Divider()
            Button(L("home.recent.hide"), action: onHide)
            Button(L("call.delete.menu")) { DeleteCallPanel.show(file: r.file) }      // PB-6 T10a
        }
        .help(L("home.recent.help.page"))
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isButton)
    }

    /// "3 decisions · 1 task"
    static func counts(_ o: CallOutcome?, kept: ServerCallFacts.Facts? = nil) -> String {
        // PB-122-int-G: a call of a project on the server whose files are gone: the numbers kept while they could be read
        if o == nil || (o?.decisions.isEmpty == true && o?.onMe.isEmpty == true), let k = kept { return counts(decisions: k.decisions, tasks: k.tasks) }
        guard let o = o else { return "" }
        return counts(decisions: o.decisions.count, tasks: o.onMe.count)
    }

    static func counts(decisions d: Int, tasks t: Int) -> String {
        var parts: [String] = []
        if d > 0 { parts.append(L(d == 1 ? "home.count.decision" : "home.count.decisions", ["n": "\(d)"])) }
        if t > 0 { parts.append(L(t == 1 ? "home.count.task" : "home.count.tasks", ["n": "\(t)"])) }
        return parts.joined(separator: " · ")
    }

    /// "Today · 14:30 · 25 min"
    static func when(_ r: CallHistory.Record) -> String {
        let c = Calendar.current
        let tf = DateFormatter(); tf.dateFormat = "HH:mm"
        let df = DateFormatter(); df.locale = Locale(identifier: L10n.lang == "uk" ? "uk_UA" : "en_US"); df.setLocalizedDateFormatFromTemplate("EEEdMMM")
        let day = ShotDemo.isToday(r.start, c) ? L("home.today") : ShotDemo.isYesterday(r.start, c) ? L("home.yesterday") : df.string(from: r.start)
        let mins = r.minutes.map { L("call.page.minutes", ["n": "\(max(1, Int($0.rounded())))"]) } ?? ""
        return [day, tf.string(from: r.start), mins].filter { !$0.isEmpty }.joined(separator: " · ")
    }

    /// One sentence from the call notes (<stem>.notes.md, rules/notes.yaml): read off the main thread via OutcomeCache.
    @MainActor static func summary(_ file: String) -> String? {
        OutcomeCache.shared.summary(file)
    }
}

/// 0.9.0: "All past calls": the old Recent list, all visible calls.
/// 0.25 (R4, board PC-PastCalls): the bar, how many calls since when, the title, the filters and Find on the right;
/// the calls grouped by week (This week, Last week) and then by month, each row with its date, what came out of it
/// and the state of its notes; on hover Summary, Follow-up and Series.
struct PastCallsView: View {
    @ObservedObject var history = CallHistory.shared
    @ObservedObject var upnext = UpNext.shared      // PB-163: missed calls
    @AppStorage("callFilterOrg") var filterOrg = ""          // 0.17.0 (B6b, D39)
    @AppStorage("callFilterProject") var filterProject = ""
    @ObservedObject private var acct = PacenoteAccount.shared
    @State var find = ""
    @Environment(\.pnTheme) var t

    var shown: [CallHistory.Record] {
        let q = find.lowercased()
        // PB-328: a remembered project that is not among these calls filters nothing (as Recent calls does), so it
        // never empties the list behind a menu that says All projects
        let project = CallFilter.projects(in: history.visible).contains { $0.root == filterProject } ? filterProject : ""
        return CallFilter.apply(history.visible, org: filterOrg, project: project)
            .filter { q.isEmpty || $0.title.lowercased().contains(q) || $0.project.lowercased().contains(q) }
    }

    /// This week, Last week, then one group a month ("October 2026").
    var groups: [(String, [CallHistory.Record])] {
        let cal = Calendar.current
        let now = ShotDemo.now
        let weekStart = cal.dateInterval(of: .weekOfYear, for: now)?.start ?? now
        let lastStart = cal.date(byAdding: .day, value: -7, to: weekStart) ?? weekStart
        let mf = DateFormatter(); mf.locale = Locale(identifier: L10n.lang == "uk" ? "uk_UA" : "en_US"); mf.setLocalizedDateFormatFromTemplate("LLLLyyyy")
        var out: [(String, [CallHistory.Record])] = []
        for r in shown.sorted(by: { $0.start > $1.start }) {
            let key = r.start >= weekStart ? L("past.g.thisWeek") : r.start >= lastStart ? L("past.g.lastWeek") : mf.string(from: r.start).capitalized
            if let i = out.firstIndex(where: { $0.0 == key }) { out[i].1.append(r) } else { out.append((key, [r])) }
        }
        return out
    }

    var body: some View {
        Group {
        if t.style == .volya { volyaBody } else {      // PB-77: Volya/VolyaPastCalls.swift
        if t.style == .daybook { dayBody } else {      // Daybook/DayCalls.swift
        VStack(spacing: 0) {
            PageBackBar(crumb: L("past.crumb"))
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    let all = history.visible
                    let since = all.map(\.start).min()
                    HStack(alignment: .bottom, spacing: 14) {
                        VStack(alignment: .leading, spacing: 6) {
                            HomeMeta(text: since.map { L("past.meta", ["n": "\(all.count)", "date": HomeRecentRow.day($0)]) } ?? L("past.metaNone"))
                            Text(t.cased(L("home.allPast"))).font(t.homeDisplay(t.style == .classic ? 32 : 40, t.titleWeight))
                                .tracking(t.dTrack * 40).foregroundStyle(PN.C.text)
                        }
                        Spacer(minLength: 8)
                        CallFilters(org: $filterOrg, project: $filterProject, records: all)
                        TextField("", text: $find, prompt: Text(L("past.find"))).labelsHidden().pageField(30).frame(width: 200)
                    }
                    .padding(.horizontal, PageMetrics.side).padding(.top, 24).padding(.bottom, 18)
                    if !filterOrg.isEmpty || !filterProject.isEmpty {
                        HStack(spacing: 10) {
                            Text(L("past.showing", ["n": "\(shown.count)"])).font(t.homeText(14)).foregroundStyle(PN.C.text2)
                            HomeLink(L("past.clear")) { filterOrg = ""; filterProject = "" }
                        }
                        .padding(.horizontal, PageMetrics.side).padding(.bottom, 10)
                    }
                    VStack(alignment: .leading, spacing: 22) {
                        if shown.isEmpty && upnext.missed.isEmpty { Text(L("past.none")).font(t.homeText(15)).foregroundStyle(PN.C.text3).pageRow(10) }
                        if filterOrg.isEmpty && filterProject.isEmpty && find.isEmpty && !upnext.missed.isEmpty {      // PB-163
                            VStack(alignment: .leading, spacing: 0) {
                                PageSectionHead(title: L("home.tag.missed"), count: "\(upnext.missed.count)")
                                ForEach(upnext.missed, id: \.id) { m in MissedCallRow(m: m) }
                            }
                        }
                        ForEach(groups, id: \.0) { g in
                            VStack(alignment: .leading, spacing: 0) {
                                PageSectionHead(title: g.0, count: "\(g.1.count)")
                                ForEach(g.1) { r in PastCallRow(r: r) { history.hide(r) } }
                            }
                        }
                        Text(L("past.foot")).font(t.homeText(13)).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
                    }
                    .padding(.horizontal, PageMetrics.side).padding(.top, 8).padding(.bottom, 36)
                }
                .environment(\.pageFlat, true)
            }
        }
        .background(PN.C.bg)
        }
        }
    }
        .trackScreen("past_calls")
    }
}

/// One row of All past calls (board PC): the date and time, the title (a mark when it came from a file), the project,
/// the length and the series, what came out of it; the state of the notes, or on hover Summary, Follow-up, Series.
struct PastCallRow: View {
    let r: CallHistory.Record
    var onHide: () -> Void
    @ObservedObject private var outcomes = OutcomeCache.shared
    @ObservedObject private var kept = ServerCallFacts.shared      // PB-122-int-G
    @State private var hover = false
    @Environment(\.pnTheme) private var t

    /// PB-77: what a row says, for both layouts: the state, its word, project and length, what came out, the series size.
    struct Facts { let transcribed: Bool; let kind: HomeTag; let tag: String; let sub: String; let outcome: String; let series: Int }

    static func facts(_ r: CallHistory.Record) -> Facts {
        let transcribed = (r.lines ?? 1) > 0
        let o = OutcomeCache.shared.outcome(r.file)
        let notes = transcribed && (RecentCard.summary(r.file) != nil || ServerCallFacts.shared.known(r.file)?.notes == true)      // PB-122-int-G: kept for a wiped server call
        let kind: HomeTag = !transcribed ? .notReady : notes ? .ready : .neutral
        let tag = L(!transcribed ? "home.tag.notTranscribed" : notes ? "home.tag.notesReady" : "home.tag.transcriptOnly")
        let series = CallPageView.series(of: r).count
        let mins = r.minutes.map { L("call.page.minutes", ["n": "\(max(1, Int($0.rounded())))"]) } ?? ""
        let sub = [r.project, mins].filter { !$0.isEmpty }.joined(separator: " · ")
        let counts = RecentCard.counts(o, kept: ServerCallFacts.shared.known(r.file))
        let outcome = !transcribed ? L("past.notTranscribed") : notes ? (counts.isEmpty ? L("past.noDecisions") : counts) : L("past.transcriptOnly")
        return Facts(transcribed: transcribed, kind: kind, tag: tag, sub: sub, outcome: outcome, series: series)
    }

    /// The row's context menu, for both layouts.
    @ViewBuilder static func menuItems(_ r: CallHistory.Record, series: Int, onHide: @escaping () -> Void) -> some View {
        if let u = r.notionURL.flatMap({ URL(string: $0) }) { Button(L("home.recent.notion")) { NSWorkspace.shared.open(u) } }
        Button(L("home.recent.transcript")) { TranscriptWindow.show(file: r.file) }
        Button(L("call.page.followup")) { FollowUpWindow.show(file: r.file) }
        if series > 1 { Button(L("call.page.series", ["n": "\(series)"])) { SeriesWindow.show(record: r) } }
        Button(L("home.recent.finder")) { NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: r.file)]) }
        Button(L("reassign.menu")) { ReassignPanel.show(file: r.file) }
        Divider()
        Button(L("home.recent.hide"), action: onHide)
        Button(L("call.delete.menu")) { DeleteCallPanel.show(file: r.file) }      // PB-6 T10a
    }

    var body: some View {
        let f = Self.facts(r)
        let (transcribed, kind, tag, series, sub, outcome) = (f.transcribed, f.kind, f.tag, f.series, f.sub, f.outcome)
        let df = CallPageView.fmt("EEEdMMMHHmm")
        HStack(alignment: .top, spacing: 14) {
            Text(df.string(from: r.start)).font(t.homeMono(12)).foregroundStyle(PN.C.text3).frame(width: 150, alignment: .leading).padding(.top, 3)
            VStack(alignment: .leading, spacing: 2) {
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Text(r.title).font(t.homeText(17, .semibold)).foregroundStyle(PN.C.text).lineLimit(1)
                    if r.source != nil {
                        Text(t.caps ? L("past.fromFile").uppercased() : L("past.fromFile")).font(t.homeMono(10, .semibold)).foregroundStyle(PN.C.text2)
                            .padding(.horizontal, 4).overlay(Rectangle().strokeBorder(PN.C.field, lineWidth: 1)).fixedSize()
                    }
                }
                HStack(spacing: 4) {
                    Text(sub).font(t.homeText(13)).foregroundStyle(PN.C.text2)
                    if series > 1 { HomeLink("· " + L("past.seriesN", ["n": "\(series)"]), size: 13) { SeriesWindow.show(record: r) } }
                }
                Text(outcome).font(t.homeMono(12)).foregroundStyle(PN.C.text3).lineLimit(1)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            if hover {
                HStack(spacing: 8) {
                    Button(L("past.btn.summary")) { CallPageWindow.show(file: r.file) }.buttonStyle(.pnRow)
                    if transcribed { Button(L("past.btn.followup")) { FollowUpWindow.show(file: r.file) }.buttonStyle(.pnRow) }
                    if series > 1 { Button(L("past.btn.series")) { SeriesWindow.show(record: r) }.buttonStyle(.pnRow) }
                }
                .fixedSize()
            } else {
                HomeTagView(kind: kind, text: tag)
            }
        }
        .pageRow(11)
        .background(hover ? PN.C.surface2 : Color.clear)
        .contentShape(Rectangle())
        .onHover { hover = $0 }
        .onTapGesture { CallPageWindow.show(file: r.file) }
        .contextMenu { Self.menuItems(r, series: series, onHide: onHide) }
        .accessibilityElement(children: .contain)
    }
}

/// 0.9.0: the Tracker screen (Tracker.swift). The old On you list stays reachable from its Tasks tab data.
struct TrackerView: View {
    var body: some View { TrackerScreen().trackScreen("tracker") }
}


/// 0.8.5 (P7, Home): a Recent row. Summary, Follow-up and Series show on hover and when the row's buttons get the
/// keyboard focus (Tab); without them the row stays quiet. The Series pill explains the series rule.
struct RecentRow: View {
    let r: CallHistory.Record
    let when: String
    let outcome: String
    var onHide: () -> Void
    @State private var hover = false
    @State private var why = false
    @FocusState private var focus: Int?

    var body: some View {
        let series = CallPageView.series(of: r).count
        // 0.8.7 (J3): the title takes the full width; "Series · N" is a pill in the subline; the actions float on hover
        VStack(alignment: .leading, spacing: 2) {
            HStack(spacing: 6) {
                Text(r.title).font(PN.Font.body.weight(.medium)).foregroundStyle(PN.C.text).lineLimit(1)
                if let src = r.source {          // 0.8.6 (B): a transcribed recording, not a call
                    Text(L(src == "link" ? "tr.mark.link" : "tr.mark.file")).font(PN.sys(10, .bold)).foregroundStyle(PN.C.text2)
                        .padding(.horizontal, 4).padding(.vertical, 1).background(PN.C.surface2, in: RoundedRectangle(cornerRadius: PN.r(4)))
                }
            }
            HStack(spacing: 6) {
                Text([when, r.project].filter { !$0.isEmpty }.joined(separator: " · ")).font(PN.Font.caption).foregroundStyle(PN.C.text3).lineLimit(1)
                if series > 1 {
                    Text("·").font(PN.Font.caption).foregroundStyle(PN.C.text3)
                    Button { why = true } label: {
                        Text(L("recent.seriesPill", ["n": "\(series)"])).font(PN.Font.caption).foregroundStyle(PN.C.accent)
                            .padding(.horizontal, 6).padding(.vertical, 1).background(Capsule().fill(PN.C.accent.opacity(0.12)))
                    }
                    .buttonStyle(.plain).focused($focus, equals: 9)
                    .popover(isPresented: $why, arrowEdge: .bottom) {
                        VStack(alignment: .leading, spacing: 8) {
                            Text(L("series.why")).pnSection()
                            Text(L("series.whyText")).font(PN.Font.body).fixedSize(horizontal: false, vertical: true)
                            Button(L("series.open")) { why = false; SeriesWindow.show(record: r) }.buttonStyle(.pnSecondary)
                        }
                        .padding(14).frame(width: 320)
                    }
                }
            }
            if !outcome.isEmpty { Text(outcome).font(PN.Font.caption).foregroundStyle(PN.C.text2).lineLimit(1) }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .overlay(alignment: .trailing) {
            let shown = hover || (focus != nil && focus != 9)
            HStack(spacing: 4) {
                Button(L("recent.summary")) {
                    if let u = r.notionURL.flatMap({ URL(string: $0) }) { NSWorkspace.shared.open(u) } else { CallPageWindow.show(file: r.file) }
                }.focused($focus, equals: 1)
                Button(L("recent.followup")) { FollowUpWindow.show(file: r.file) }.focused($focus, equals: 2)
                if series > 1 { Button(L("recent.series")) { SeriesWindow.show(record: r) }.focused($focus, equals: 3) }
            }
            .buttonStyle(.pnTertiary)
            .padding(.leading, 8)
            .background(PN.C.bg.opacity(shown ? 0.95 : 0))
            .opacity(shown ? 1 : 0)
        }
        .padding(.vertical, 8)
        .frame(maxWidth: .infinity, alignment: .leading)
        .contentShape(Rectangle())
        .onHover { hover = $0 }
        .onTapGesture { CallPageWindow.show(file: r.file) }       // 0.8: the call page (spec 4.4)
        .contextMenu {
            if let u = r.notionURL.flatMap({ URL(string: $0) }) { Button(L("home.recent.notion")) { NSWorkspace.shared.open(u) } }
            Button(L("home.recent.transcript")) { TranscriptWindow.show(file: r.file) }
            Button(L("call.page.followup")) { FollowUpWindow.show(file: r.file) }
            if series > 1 { Button(L("call.page.series", ["n": "\(series)"])) { SeriesWindow.show(record: r) } }
            Button(L("home.recent.finder")) { NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: r.file)]) }
            Button(L("reassign.menu")) { ReassignPanel.show(file: r.file) }      // 0.10.1 (A3)
            Divider()
            Button(L("home.recent.hide"), action: onHide)
            Button(L("call.delete.menu")) { DeleteCallPanel.show(file: r.file) }      // PB-6 T10a
        }
        .help(L("home.recent.help.page"))
    }
}


/// 0.8.6 (D3): the trash icon on the hover of an On you row.
struct RemoveButton: View {
    let run: () -> Void
    @State private var hover = false
    var body: some View {
        Button(action: run) { Image(systemName: "trash").font(PN.sys(11)) }
            .buttonStyle(.plain).foregroundStyle(PN.C.text3)
            .opacity(hover ? 1 : 0.0001)
            .onHover { hover = $0 }
            .help(L("ntask.removeHelp")).accessibilityLabel(L("ntask.removeHelp"))
    }
}
