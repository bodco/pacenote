// Volya layout of Home (PB-77, group 1 of Task 4: Main, HomeDark, HomeEmpty; handoff spec sections 4, 5, 8).
// One view model, two layouts: this is an extension of HomeView (the model: its state, its data and its actions), so
// nothing here reads a file, calls the network or decides what a call's state is. The pieces are the shared Volya
// components only; every colour comes from the theme tokens (Dark follows 4.9 through them: a panel is a glass card there).
// Layout rules in force: a light page with white cards (4.1); at most one VPanel per screen (This week); time, counts
// and states are small chips or text, never a big number (4.2, 4.3); selected = accent (4.4); End call is a plain link,
// never red (4.5); the primary action carries the arrow (4.6); window minimum and reflow stay those of Home (4.8).

import SwiftUI
import LiveTipsCore

/// Layout numbers of the Volya Home (spec 3.6: page padding 20, gap between cards 14).
enum VH {
    static let page: CGFloat = 20
    static let gapCard: CGFloat = 14
    static let gapRow: CGFloat = 12
    static let aside: CGFloat = 360
    static let column: CGFloat = 340
    static let header: CGFloat = 56
    static let mark: CGFloat = 26
    static let bodyMax: CGFloat = 640
    static let listLimit = 4
    static let listLimitTomorrow = 3
    /// The longest organization name the header chip shows before it is cut.
    static let orgMax = 24
}

extension HomeTag {
    /// The state chip of a tag (spec 4.3: a dot and the word, never colour alone).
    var chipState: VChipState {
        switch self {
        case .notReady: return .needs
        case .ready: return .ready
        case .rec: return .rec
        case .answer: return .info
        case .neutral: return .off
        }
    }
}

extension HomeView {
    // MARK: page

    var volyaHomeBody: some View {
        VStack(spacing: 0) {
            volyaHeader
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    if bannersOn { banners }
                    VStack(alignment: .leading, spacing: VH.gapCard) {
                        volyaHero
                        if showAllCalls && calendarOn && !firstLaunch { volyaComingUp }
                        if !firstLaunch { volyaLower }
                    }
                    .padding(VH.page)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
        .background(Color(pnHex: t.bg))
    }

    private func vText(_ s: String, size: CGFloat = VM.body, weight: Font.Weight = .regular, ink3: Bool = false) -> some View {
        Text(s).font(t.font(.text, size, weight)).foregroundStyle(Color(pnHex: ink3 ? t.ink3 : t.ink2))
            .fixedSize(horizontal: false, vertical: true)
    }

    private func vCaption(_ s: String) -> some View { vText(s, size: VM.caption, ink3: true) }

    // MARK: header

    /// The whole header reflows (spec 4.8, the window's minimum is 680 pt): one row with labelled buttons; one row with
    /// icon buttons and the problems as a count; two rows (the tabs and the status above, the filter and the actions
    /// below). The last tier fits 680 pt by construction: the org name is cut to VH.orgMax characters, the status is the count.
    private var volyaHeader: some View {
        ViewThatFits(in: .horizontal) {
            HStack(alignment: .center, spacing: VH.gapRow) {
                volyaNav; volyaOrgFilter; Spacer(minLength: VM.gap); IntegrationHealthIcon(); volyaStatus(compact: false); volyaHeaderButtons(icons: false)
            }
            .frame(height: VH.header)
            HStack(alignment: .center, spacing: VH.gapRow) {
                volyaNav; volyaOrgFilter; Spacer(minLength: VM.gap); IntegrationHealthIcon(); volyaStatus(compact: true); volyaHeaderButtons(icons: true)
            }
            .frame(height: VH.header)
            VStack(alignment: .leading, spacing: VM.gap) {
                HStack(alignment: .center, spacing: VH.gapRow) { volyaNav; Spacer(minLength: VM.gap); IntegrationHealthIcon(); volyaStatus(compact: true) }
                HStack(alignment: .center, spacing: VH.gapRow) { volyaOrgFilter; Spacer(minLength: VM.gap); volyaHeaderButtons(icons: true) }
            }
            .padding(.vertical, VM.gap)
        }
        .padding(.horizontal, VH.page)
    }

    private var volyaNav: some View {
        HStack(alignment: .center, spacing: VH.gapRow) {
            PacenoteSymbol(height: VH.mark).accessibilityLabel(L("app.name"))
            if !VariantBadgeText.text.isEmpty { VariantBadge(text: VariantBadgeText.text) }     // PB-278: "Dev" next to the mark; Prod draws nothing
            HStack(spacing: VM.gap) {
                VChip(text: L("home.nav.home"), kind: .selected, action: { nav.path = [] })
                if trackerOn { VChip(text: L("home.nav.tracker")) { nav.open(.tracker) } }
                if TeamStore.visible { VChip(text: L("team.tab")) { nav.open(.team) } }
                if acct.me?.showsConsole == true {
                    HStack(spacing: VM.tight) {
                        VChip(text: L("console.tab")) { nav.open(.console) }
                        if acct.me?.staff == true { PlatformHealthBadge() }
                    }
                }
            }
        }
        .fixedSize()
    }

    /// The organization filter as a chip; a long name is cut so the header never pushes an action out.
    @ViewBuilder private var volyaOrgFilter: some View {
        if let me = acct.me, me.showsOrgFilter {
            let name = filterOrg.isEmpty ? L("org.filter.all") : (me.org(filterOrg)?.name ?? L("org.filter.all"))
            Menu {
                Button(L("org.filter.all")) { filterOrg = "" }
                Divider()
                ForEach(me.orgs) { o in Button(o.name) { filterOrg = o.id } }
            } label: {
                VChip(text: name.count > VH.orgMax ? String(name.prefix(VH.orgMax)) + "…" : name)
            }
            .menuStyle(.button).buttonStyle(.plain).menuIndicator(.hidden).fixedSize()
            .help(L("org.filter.help")).accessibilityLabel(name)
        }
    }

    /// "AI ok" (the AI status chip keeps its popover), or the problems as one needs-you chip: one is a button, several a
    /// menu; compact: always the count, so a long problem text never widens the header.
    @ViewBuilder private func volyaStatus(compact: Bool) -> some View {
        let ps = problems
        if ps.isEmpty {
            HomeAIStatus()
        } else if ps.count == 1, !compact, let p = ps.first {
            VChip(text: p.text, kind: .state(.needs), action: p.run).fixedSize()
        } else {
            Menu { ForEach(ps) { p in Button(p.text, action: p.run) } } label: {
                VChip(text: L("home.pill.n", ["n": "\(ps.count)"]), kind: .state(.needs))
            }
            .menuStyle(.button).buttonStyle(.plain).menuIndicator(.hidden).fixedSize()
            .accessibilityLabel(L("home.pill.n", ["n": "\(ps.count)"]))
        }
    }

    private func volyaHeaderButtons(icons: Bool) -> some View {
        HStack(spacing: VM.gap) {
            if history.records.isEmpty {
                VButton(symbol: "magnifyingglass", accessibilityLabel: L("memory.afterFirst")) { StartCallWindow.show(delegate: app) }
            } else {
                VButton(symbol: "magnifyingglass", accessibilityLabel: L("memory.help")) { MemoryWindow.show() }.keyboardShortcut("f", modifiers: .command)
            }
            VButton(symbol: "waveform", accessibilityLabel: L("tr.window")) { TranscribeWindow.show() }
            if calendarOn { CalendarRefreshButton(place: "home", shortcut: true).frame(width: VM.buttonInline, height: VM.buttonInline) }
            VButton(symbol: "slider.horizontal.3", accessibilityLabel: L("home.settings")) { SettingsWindow.show() }
            if !live {
                if icons {
                    VButton(symbol: "calendar.badge.plus", accessibilityLabel: L("home.planCall")) { planCall() }
                } else {
                    VButton(L("home.planCall"), kind: .secondary, height: VM.buttonInline) { planCall() }
                        .help(L("home.planCall.help"))
                }
                VButton(L("home.callNow"), kind: .primary, arrow: true, symbol: "plus", height: VM.buttonInline) { newCallNow() }
                    .keyboardShortcut("n", modifiers: .command).help(L("home.newCall.help"))
            }
        }
        .fixedSize()
    }

    // MARK: hero

    @ViewBuilder var volyaHero: some View {
        if live { volyaGrid { volyaLiveCard } aside: { volyaLaterCard } }
        else if firstLaunch { volyaWelcome }
        else if !calendarOn { volyaNoCalendar }
        else if let n = nextCall {
            if bannersOn || showAllCalls { volyaCallCard(n) } else { volyaGrid { volyaCallCard(n) } aside: { volyaLaterCard } }
        }
        else { volyaEmptyCard }
    }

    /// The hero on the left, the rest of the day on the right; in a narrow window the day goes under it.
    private func volyaGrid<A: View, B: View>(@ViewBuilder _ left: () -> A, @ViewBuilder aside: () -> B) -> some View {
        let l = left(), r = aside()
        return ViewThatFits(in: .horizontal) {
            HStack(alignment: .top, spacing: VH.gapCard) {
                l.frame(minWidth: VH.column, maxWidth: .infinity, alignment: .topLeading)
                r.frame(width: VH.aside, alignment: .topLeading)
            }
            VStack(alignment: .leading, spacing: VH.gapCard) { l; r }
        }
    }

    private func volyaCountdownText(_ c: (pre: String, num: String, unit: String)) -> String {
        [c.pre, c.num, c.unit].filter { !$0.isEmpty }.joined(separator: " ")
    }

    /// The next call: when (a chip), what it is, who is on it, whether it is ready, the actions.
    private func volyaCallCard(_ r: Ahead) -> some View {
        let st = state(of: r)
        let (k, txt) = tag(r, st)
        let people = Self.peopleLine(r.event?.attendees ?? r.model?.participants ?? [])
        return VCard {
            HStack(spacing: VM.gap) {
                VChip(text: volyaCountdownText(countdown(r)), kind: .state(.info))
                VChip(text: txt, kind: .state(k.chipState))
            }
            Button { openCall(r) } label: { VTitle(text: r.title, size: .m) }
                .buttonStyle(.plain).help(L("home.openCall.help")).accessibilityAddTraits(.isHeader)
            vCaption(metaLine(r))
            if !people.isEmpty { vText(L("home.hero.people", ["people": people])) }
            vText(briefLine(r, st)).lineLimit(2).help(briefLine(r, st))      // PB-163 design: a long prep failure reason stays at 2 lines
            volyaOverlaps(r)
            ViewThatFits(in: .horizontal) {
                HStack(spacing: VH.gapRow) { volyaHeroButtons(r, st) }
                VStack(alignment: .leading, spacing: VM.gap) { HStack(spacing: VH.gapRow) { volyaHeroButtons(r, st, link: false) }; volyaHeroLink(r, st) }
            }
        }
    }

    private func volyaOverlaps(_ r: Ahead) -> some View {
        ForEach(overlaps(r, ahead), id: \.id) { e in
            HStack(spacing: VM.gap) {
                VChip(text: L("home.tag.overlap"), kind: .state(.needs), small: true)
                vText(L("home.check.overlaps", ["title": e.title]) + ", " + Self.hhmm(e.start) + "-" + Self.hhmm(e.end), size: VM.caption)
                VButton(L("home.overlap.hide"), kind: .link, height: VM.buttonInline) { hide(e.id) }
            }
        }
    }

    @ViewBuilder private func volyaHeroButtons(_ r: Ahead, _ st: CallState, link: Bool = true) -> some View {
        let a = heroActions(r, st)
        if a.busy != nil {
            VButton(a.primary, kind: .primary, isRunning: true) {}.disabled(true)      // the progress is in the title ("Preparing 40%")
        } else {
            VButton(a.primary, kind: .primary, arrow: true, action: a.run).keyboardShortcut(.defaultAction)
        }
        VButton(a.second, kind: .secondary, symbol: a.secondPlay ? "play" : nil, isRunning: a.secondBusy, action: a.secondRun).disabled(a.secondBusy)
        if link { volyaHeroLink(r, st) }
    }

    @ViewBuilder private func volyaHeroLink(_ r: Ahead, _ st: CallState) -> some View {
        if st == .ready { VButton(L("talk.prepareAgain"), kind: .link, height: VM.buttonInline) { prepare(r) } }
        else if st == .preparing || st == .queued {
            VButton(L("common.cancel"), kind: .link, height: VM.buttonInline) { if st == .preparing { runner.cancel() } else if let m = r.model { upnext.unqueue(m) } }
        }
        else { VButton(L("home.hero.openPage"), kind: .link, height: VM.buttonInline) { openCall(r) } }
    }

    /// The live call: Recording and the time on the call as chips, Show tips, the Meeting Sheet, End the call (a link, not red).
    private var volyaLiveCard: some View {
        let li = liveInfo
        return VCard {
            HStack(spacing: VM.gap) {
                VChip(text: li.waiting ? L("menubar.status.waiting") : L("home.live"), kind: .state(.rec))
                if let s = li.since, status.state == "recording" {
                    Text(L("home.hero.onCallFor") + " ").font(t.font(.text, VM.caption)).foregroundStyle(Color(pnHex: t.ink2))
                        + (ShotDemo.active ? Text(ShotDemo.elapsed(since: s)) : Text(s, style: .timer)).monospacedDigit().font(t.font(.mono, VM.mono)).foregroundStyle(Color(pnHex: t.ink))
                }
                if !li.waiting { VChip(text: L("home.hero.listening"), kind: .state(li.hasBrief || li.preparing ? .ready : .needs), small: true) }
            }
            if !li.meta.isEmpty { vCaption(li.meta) }
            Button { app.showTips() } label: { VTitle(text: li.title, size: .m) }
                .buttonStyle(.plain).help(L("menubar.showTips")).accessibilityAddTraits(.isHeader)
            if !li.people.isEmpty { vText(L("home.hero.people", ["people": li.people])) }
            vText(li.briefText + li.counts)
            HStack(spacing: VH.gapRow) {
                VButton(L("menubar.showTips"), kind: .primary, arrow: true) { app.showTips() }.keyboardShortcut(.defaultAction)
                if !li.preparing {
                    VButton(li.hasBrief ? L("home.hero.openSheet") : L("bb.prepareNow"), kind: .secondary) { li.hasBrief ? openReadySheet() : openLiveSheet() }
                }
                VButton(L("home.hero.endCall"), kind: .link, height: VM.buttonInline) { endCall() }
            }
        }
    }

    /// The rest of today and tomorrow: one card, a row per call with its state chip; See the whole week opens Coming up.
    private var volyaLaterCard: some View {
        let ld = laterData
        let (rest, today, tomorrow, notReady) = (ld.rest, ld.today, ld.tomorrow, ld.notReady)
        return VCard {
            HStack(spacing: VM.gap) {
                VTitle("home.laterToday", size: .section)
                if notReady > 0 { VChip(text: L("home.nNotReady", ["n": "\(notReady)"]), kind: .state(.needs), small: true) }
            }
            if today.isEmpty && tomorrow.isEmpty { vText(L("home.later.empty")) }
            ForEach(today.prefix(VH.listLimit)) { r in volyaAsideRow(r) }
            if !tomorrow.isEmpty {
                VTitle("home.tomorrowHead", size: .section)
                ForEach(tomorrow.prefix(VH.listLimitTomorrow)) { r in volyaAsideRow(r) }
            }
            if !rest.isEmpty { VButton(L("home.seeWeek"), kind: .link, height: VM.buttonInline) { showAllCalls = true } }
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel(L("home.laterToday"))
    }

    private func volyaAsideRow(_ r: Ahead, weekday: Bool = false) -> some View {
        let st = state(of: r)
        let (k, txt) = tag(r, st)
        let f = DateFormatter(); f.locale = Locale(identifier: L10n.lang == "uk" ? "uk_UA" : "en_US"); f.dateFormat = "EEE HH:mm"
        let when = weekday && !ShotDemo.isToday(r.start) ? f.string(from: r.start) : Self.hhmm(r.start)
        return Button { openCall(r) } label: {
            VRow(title: r.title, sub: when) { VChip(text: txt, kind: .state(k.chipState), small: true) }
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain).help(L("home.openCall.help"))
        .contextMenu { callMenuItems(r, st) }
    }

    /// Nothing else today (HomeEmpty): the one line the app has for it (home.empty.body) and the three ways on.
    private var volyaEmptyCard: some View {
        let sync = cal.lastSync.map { L("home.empty.synced", ["t": Self.hhmm($0)]) } ?? ""
        return VCard {
            HStack(spacing: VH.gapRow) {
                VTile(content: .icon("calendar"))
                vCaption([todayLine, sync].filter { !$0.isEmpty }.joined(separator: " · "))
            }
            vText(L("home.empty.body"), size: VM.titleSection).frame(maxWidth: VH.bodyMax, alignment: .leading)
            HStack(spacing: VH.gapRow) {
                VButton(L("home.startCallNow"), kind: .primary, arrow: true) { newCallNow() }
                VButton(L("home.planCall"), kind: .secondary) { planCall() }
                VButton(L("home.empty.transcribe"), kind: .link, height: VM.buttonInline) { TranscribeWindow.show() }
            }
        }
    }

    /// No calendar: see your day here, connect a calendar or plan by hand; calls planned by hand on the right.
    private var volyaNoCalendar: some View {
        let planned = upnext.visible.sorted { $0.callDate < $1.callDate }
        return volyaGrid {
            VCard {
                vCaption(todayLine + " · " + L("home.nocal.meta"))
                VTitle("home.seeDay.title", size: .m)
                vText(L("home.seeDay.body")).frame(maxWidth: VH.bodyMax, alignment: .leading)
                HStack(spacing: VH.gapRow) {
                    VButton(L("home.connectCalendar"), kind: .primary, arrow: true) { cal.connect() }
                    VButton(L("home.planByHand"), kind: .secondary) { planCall() }
                }
            }
        } aside: {
            VCard {
                VTitle("home.planned", size: .section)
                ForEach(planned, id: \.id) { m in
                    let r = Ahead(id: m.id.uuidString, event: nil, model: m, start: m.callDate)
                    volyaAsideRow(r, weekday: true)
                }
                vCaption(L("home.planned.note"))
            }
        }
    }

    /// First launch: welcome and what Pacenote does on the left, the three steps on the right.
    private var volyaWelcome: some View {
        let notion = SettingsWindow.model.notionConnected
        let done = [aiReady, calendarOn, notion]
        let firstOpen = done.firstIndex(of: false)
        return volyaGrid {
            VCard {
                vCaption(L("home.first.meta"))
                VTitle(text: L("home.welcome.pre") + " " + L("app.name"), size: .m)
                vText(L("home.welcome.body")).frame(maxWidth: VH.bodyMax, alignment: .leading)
                vText(L("home.welcome.anyway"), weight: .semibold)
                VButton(L("home.startCallNow"), kind: .secondary, symbol: "play") { newCallNow() }
                vCaption(L("home.welcome.anywayHelp"))
            }
        } aside: {
            VCard {
                HStack {
                    VTitle("home.steps.title", size: .section)
                    Spacer()
                    VChip(text: L("home.steps.nOf", ["n": "\(done.filter { $0 }.count)"]), small: true)
                }
                volyaStep(1, L("home.steps.claude"), L("home.steps.claude.sub"), done: done[0], main: firstOpen == 0) { SettingsWindow.show(tab: "ai") }
                volyaStep(2, L("home.steps.calendar"), L("home.steps.calendar.sub"), done: done[1], main: firstOpen == 1) { cal.connect() }
                volyaStep(3, L("home.steps.notion"), L("home.steps.notion.sub"), done: done[2], main: firstOpen == 2) { SettingsWindow.show(tab: "notion") }
            }
        }
    }

    private func volyaStep(_ n: Int, _ title: String, _ sub: String, done: Bool, main: Bool, run: @escaping () -> Void) -> some View {
        VRow(title: title, sub: sub) {
            if done { VChip(text: L("home.steps.done"), kind: .state(.ready), small: true) }
            else if main { VButton(n == 1 ? L("home.hero.connectAI") : L("home.finish.connect"), kind: .primary, height: VM.buttonInline, action: run) }
            else { VButton(L("home.finish.connect"), kind: .secondary, height: VM.buttonInline, action: run) }
        }
        .accessibilityElement(children: .combine)
    }

    // MARK: Coming up

    private var volyaComingUp: some View {
        let rest = laterData.rest
        return VCard {
            HStack(spacing: VH.gapRow) {
                VTitle("home.comingUp", size: .section)
                if !hiddenNow.isEmpty {
                    vCaption(L("home.hiddenUndo", ["n": "\(hiddenNow.count)"]))
                    VButton(L("ntask.undo"), kind: .link, height: VM.buttonInline) { undoHide() }
                }
                Spacer()
                if cal.access == .granted {
                    VButton(L("home.calendars"), kind: .link, height: VM.buttonInline) { pickCalendars = true }
                        .popover(isPresented: $pickCalendars, arrowEdge: .bottom) { CalendarPicker() }
                }
                VButton(L("ntask.showLess"), kind: .secondary, height: VM.buttonInline) { showAllCalls = false }
            }
            if rest.isEmpty { vText(L("home.later.empty")) }
            ForEach(rest) { r in volyaListRow(r) }
        }
    }

    private func volyaListRow(_ r: Ahead) -> some View {
        let st = state(of: r)
        let (k, txt) = tag(r, st)
        let f = DateFormatter(); f.locale = Locale(identifier: L10n.lang == "uk" ? "uk_UA" : "en_US"); f.dateFormat = "EEE HH:mm"
        let when = ShotDemo.isToday(r.start) ? L("home.today") + " " + Self.hhmm(r.start) : f.string(from: r.start)
        let people = (r.event?.attendees ?? r.model?.participants ?? []).prefix(3).joined(separator: ", ")
        let over = overlaps(r, ahead).first.map { L("home.check.overlaps", ["title": $0.title]) } ?? ""
        let proj = r.model.map { $0.target.isEmpty ? "" : $0.targetName } ?? ""
        let sub = [when, proj, people, over].filter { !$0.isEmpty }.joined(separator: " · ")
        return HStack(spacing: VM.gap) {
            Button { openCall(r) } label: { VRow(title: r.title, sub: sub) { VChip(text: txt, kind: .state(k.chipState), small: true) }.contentShape(Rectangle()) }
                .buttonStyle(.plain)
            Menu { callMenuItems(r, st) } label: { Image(systemName: "ellipsis").foregroundStyle(Color(pnHex: t.ink2)) }
                .menuStyle(.borderlessButton).menuIndicator(.hidden).fixedSize().accessibilityLabel(L("home.more"))
        }
        .contextMenu { callMenuItems(r, st) }
    }

    // MARK: Recent calls and This week

    private var volyaLower: some View {
        ViewThatFits(in: .horizontal) {
            HStack(alignment: .top, spacing: VH.gapCard) {
                volyaRecent.frame(minWidth: VH.column, maxWidth: .infinity, alignment: .topLeading)
                volyaWeek.frame(minWidth: VH.column, maxWidth: .infinity, alignment: .topLeading)
            }
            VStack(alignment: .leading, spacing: VH.gapCard) { volyaRecent; volyaWeek }
        }
    }

    private var volyaRecent: some View {
        let rd = recentData
        let (projects, f, rs) = (rd.projects, rd.filter, rd.rows)
        return VCard {
            if f.showsTeam { HomeTeamCalendar(rows: homeTeam.shared, failed: homeTeam.loadFailed, loaded: homeTeam.loaded) }
            HStack(spacing: VH.gapRow) {
                VTitle("home.recentCalls", size: .section)
                Spacer(minLength: VM.gap)
                if TeamStore.visible {
                    VSegmented(options: [VOption(TeamCalendar.Filter.mine, L("teamcal.filter.mine")),
                                         VOption(TeamCalendar.Filter.team, L("teamcal.filter.team")),
                                         VOption(TeamCalendar.Filter.all, L("teamcal.filter.all"))],
                               selection: Binding(get: { f }, set: { callFilterRaw = $0.rawValue }))
                        .fixedSize().accessibilityLabel(L("teamcal.filter"))
                }
                if projects.count > 1 && f.showsMine {
                    Menu {
                        Button(L("proj.filter.all")) { filterProject = "" }
                        Divider()
                        ForEach(projects, id: \.root) { p in Button(CallFilter.label(p)) { filterProject = p.root } }
                    } label: {
                        VChip(text: filterProject.isEmpty ? L("proj.filter.all") : (projects.first { $0.root == filterProject }.map(CallFilter.label) ?? L("proj.filter.all")))
                    }
                    .menuStyle(.button).buttonStyle(.plain).menuIndicator(.hidden).fixedSize().help(L("proj.filter.help"))
                }
                if !history.visible.isEmpty { VButton(L("home.allPast"), kind: .link, height: VM.buttonInline) { nav.open(.pastCalls) } }
            }
            let missedRows = f.showsMine ? recentMissed : []      // PB-163
            ForEach(missedRows, id: \.id) { m in
                Button { UpcomingPages.open(m) } label: {
                    VRow(title: m.effectiveTitle, sub: [HomeRecentRow.day(m.callDate), L("home.missed.sub")].joined(separator: " · ")) {
                        VChip(text: L("home.tag.missed"), kind: .state(HomeTag.notReady.chipState), small: true)
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain).help(L("home.missed.help"))
                .contextMenu {
                    Button(L("home.missed.open")) { UpcomingPages.open(m) }
                    Divider()
                    Button(L("home.missed.delete")) { UpNext.shared.remove(m) }
                }
            }
            if rs.isEmpty && missedRows.isEmpty { vText(L("home.recent.empty")) }
            ForEach(Array(rs.enumerated()), id: \.offset) { _, row in
                switch row {
                case .left(let r): volyaRecentRow(r)
                case .right(let c): HomeTeamCallRow(c: c)
                }
            }
        }
    }

    private func volyaRecentRow(_ r: CallHistory.Record) -> some View {
        let (kind, tag, sub) = HomeRecentRow.facts(r)
        return Button { CallPageWindow.show(file: r.file) } label: {
            VRow(title: r.title, sub: [HomeRecentRow.day(r.start), sub].filter { !$0.isEmpty }.joined(separator: " · ")) {
                VChip(text: tag, kind: .state(kind.chipState), small: true)
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain).help(L("home.recent.help.page"))
        .contextMenu { HomeRecentRow.menuItems(r) { history.hide(r) } }
    }

    /// This week: the one panel of the screen. Calls, hours and prepared calls are small chips (spec 4.2), then the facts.
    private var volyaWeek: some View {
        let w = weekData
        let (limits, notTr) = (w.limits, w.notTranscribed)
        let stats = ["\(w.calls) " + L("home.week.calls"), w.hoursText + " " + L("home.week.hoursOnCalls"),
                     "\(w.prepared)/\(w.calls) " + L("home.week.prepared")]
        return VPanel {
            HStack {
                VTitle("home.week", size: .section)
                Spacer()
                VButton(L("home.week.detailsTitle"), kind: .link, height: VM.buttonInline) { nav.open(.stats) }
            }
            HStack(spacing: VM.gap) { ForEach(stats, id: \.self) { VChip(text: $0, kind: .plain, small: true) } }
            volyaFact(L("home.week.spend"), w.spendLine)
            if !limits.isEmpty { volyaFact(L("home.week.limits"), limits) }
            if let first = notTr.first {
                HStack {
                    Text(L("home.week.notTranscribed")).font(t.font(.text, VM.body)).foregroundStyle(Color(pnHex: t.panelInk))
                    Spacer(minLength: VM.gap)
                    VButton(L(notTr.count == 1 ? "home.week.notTranscribed.one" : "home.week.notTranscribed.many", ["n": "\(notTr.count)"]),
                            kind: .link, height: VM.buttonInline) { CallPageWindow.show(file: first.file) }
                }
            }
        }
    }

    private func volyaFact(_ key: String, _ value: String) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: VM.gap) {
            Text(key).font(t.font(.text, VM.body)).foregroundStyle(Color(pnHex: t.panelInk))
            Spacer(minLength: VM.gap)
            Text(value).font(t.font(.mono, VM.mono)).foregroundStyle(Color(pnHex: t.panelInk2)).lineLimit(1)
        }
    }
}
