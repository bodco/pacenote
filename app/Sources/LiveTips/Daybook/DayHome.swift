// The Day screen (style Daybook, owner 23.12.2026): the side menu, the day as a time line and one open call. The same state
// and the same actions as the other layouts of Home (HomeWindow.swift); this file only says where things stand.
// Two calls at the same time: Pacenote never picks one, it asks which one the PM joins.

import AppKit
import SwiftUI
import LiveTipsCore

// MARK: the side menu

/// A row of the side menu: a sign over its name.
struct DayRailItem: View {
    let symbol: String
    let title: String
    var help = ""
    var on = false
    let run: () -> Void
    @State private var hover = false

    var body: some View {
        Button(action: run) { DayRailFace(symbol: symbol, title: title, on: on, hover: hover) }
        .buttonStyle(.plain).onHover { hover = $0 }
        .help(help.isEmpty ? title : help)
        .accessibilityAddTraits(on ? .isSelected : [])
    }
}

/// The sign and the name of a row; the rows get lower in a low window (`dayRailHeight`).
struct DayRailFace: View {
    let symbol: String
    let title: String
    var on = false
    var hover = false
    @Environment(\.pnTheme) private var t
    @Environment(\.dayRailHeight) private var height

    var body: some View {
        VStack(spacing: height < 56 ? 1 : 4) {
            Image(systemName: symbol).font(.system(size: 16, weight: .medium)).frame(height: 20)
            Text(title).font(t.homeText(12, on ? .semibold : .regular)).lineLimit(1).minimumScaleFactor(0.8)
        }
        .foregroundStyle(on || hover ? PN.C.text : PN.C.text2)
        .frame(maxWidth: .infinity).frame(height: height)
        .background(on ? PN.C.bg : hover ? PN.C.text.opacity(0.06) : .clear, in: RoundedRectangle(cornerRadius: t.radiusButton))
        .contentShape(Rectangle())
    }
}

private struct DayRailHeightKey: EnvironmentKey { static let defaultValue: CGFloat = 56 }
extension EnvironmentValues {
    var dayRailHeight: CGFloat {
        get { self[DayRailHeightKey.self] }
        set { self[DayRailHeightKey.self] = newValue }
    }
}

/// Which organization Calls shows (owner 23.12.2026: on top of the menu). Only with more than one organization. The day
/// always shows every call: a call of another organization must not be missed.
struct DayOrgPicker: View {
    let me: PacenoteServer.Me
    @Binding var org: String        // "" all
    @Environment(\.pnTheme) private var t

    var body: some View {
        let o = me.org(org)
        let name = o?.name ?? L("org.filter.all")
        Menu {
            Picker(L("org.head"), selection: Binding(get: { me.org(org) == nil ? "" : org }, set: { org = $0 })) {
                Text(L("org.filter.all")).tag("")
                ForEach(me.orgs) { Text($0.name).tag($0.id) }
            }
            .pickerStyle(.inline).labelsHidden()
        } label: {
            HStack(spacing: 4) {
                Group {
                    if let o { Text(PeopleSides.initials(o.name)).font(t.homeText(13, .semibold)) }
                    else { Image(systemName: "square.stack").font(.system(size: 14, weight: .medium)) }
                }
                .foregroundStyle(PN.C.text).frame(width: 34, height: 34)
                .background(PN.C.text.opacity(0.1), in: RoundedRectangle(cornerRadius: 10))
                Image(systemName: "chevron.down").font(.system(size: 9, weight: .semibold)).foregroundStyle(PN.C.text2)
            }
            .frame(maxWidth: .infinity).frame(height: 40).contentShape(Rectangle())
        }
        .menuStyle(.button).buttonStyle(.plain).menuIndicator(.hidden)
        .help(L("day.org.help", ["org": name]))
        .accessibilityLabel(L("org.team")).accessibilityValue(name)
    }
}

/// Console and Platform behind one row, when the window is too low for both.
struct DayConsoleMore: View {
    let open: Bool
    let staff: Bool
    let go: () -> Void

    var body: some View {
        Menu {
            Button(L("console.tab")) { ConsoleSession.shared.showOrganization(); go() }
            if staff { Button(L("day.nav.platform")) { ConsoleSession.shared.showPlatform(); go() } }
        } label: { DayRailFace(symbol: "ellipsis", title: L("day.nav.more"), on: open) }
        .menuStyle(.button).buttonStyle(.plain).menuIndicator(.hidden)
        .help(staff ? L("console.tab") + ", " + L("day.nav.platform") : L("console.tab"))
        .overlay(alignment: .topTrailing) { if staff { PlatformHealthBadge().padding(8) } }
    }
}

/// Console for everyone signed in (who runs nothing sees their own page), and Platform as its own row for Pacenote staff. Both open the same tab.
struct DayConsoleRows: View {
    let open: Bool
    let staff: Bool
    let go: () -> Void
    @ObservedObject private var session = ConsoleSession.shared

    var body: some View {
        let platform = staff && (session.zone == .platform || session.platformBusy)
        DayRailItem(symbol: "building.2", title: L("console.tab"), on: open && !platform) { session.showOrganization(); go() }
        if staff {
            DayRailItem(symbol: "square.3.layers.3d", title: L("day.nav.platform"), on: open && platform) { session.showPlatform(); go() }
                .overlay(alignment: .topTrailing) { PlatformHealthBadge().padding(8) }
        }
    }
}

extension HomeView {
    /// The side menu. It stays on every screen of the window; the shortcuts of the day work only on the day itself.
    /// The daily work on top, what is opened rarely below a line. A low window gets lower rows and one row "More".
    var dayRail: some View {
        ViewThatFits(in: .vertical) {
            dayRailColumn(low: false)
            dayRailColumn(low: true).environment(\.dayRailHeight, 46)
        }
        .frame(width: 96)
        .background(PN.C.surface2)
        .accessibilityElement(children: .contain)
    }

    private func dayRailColumn(low: Bool) -> some View {
        let on = nav.path.last
        let day = nav.path.isEmpty
        return VStack(spacing: low ? 3 : 6) {
            if let me = acct.me, me.showsOrgFilter { DayOrgPicker(me: me, org: $filterOrg) }
            Menu {
                Button(L("home.callNow")) { newCallNow() }
                Button(L("home.planCall")) { planCall() }
                Divider()
                Button(L("tr.window")) { TranscribeWindow.show() }
            } label: {
                VStack(spacing: 4) {
                    Image(systemName: "plus").font(.system(size: 16, weight: .semibold)).frame(height: 20)
                    Text(L("day.new")).font(t.homeText(12, .semibold)).lineLimit(1)
                }
                .foregroundStyle(PN.C.onAccent).frame(maxWidth: .infinity).frame(height: low ? 48 : 56)
                .background(PN.C.accentFill, in: RoundedRectangle(cornerRadius: t.radiusButton))
                .contentShape(Rectangle())
            }
            .menuStyle(.button).buttonStyle(.plain).menuIndicator(.hidden)
            .help(L("day.new.help")).accessibilityLabel(L("day.new.name"))
            .background { if day && !live { dayShortcut("n") { newCallNow() } } }
            .padding(.bottom, low ? 4 : 10)

            // from another screen it leads back to what was open on the day; on the day itself it leaves the preparation
            DayRailItem(symbol: "calendar", title: L("day.nav"), on: day) { if day { DayPrep.shared.hide() } else { nav.path = [] } }
            DayRailItem(symbol: "waveform", title: L("day.nav.calls"), help: L("home.allPast"), on: on == .pastCalls) { dayGo(.pastCalls) }
            if trackerOn { DayRailItem(symbol: "checklist", title: L("day.nav.tasks"), help: L("home.nav.tracker"), on: on == .tracker) { dayGo(.tracker) } }
            if TeamStore.visible { DayRailItem(symbol: "person.2", title: L("team.tab"), on: on == .team) { dayGo(.team) } }
            if !history.records.isEmpty {
                DayRailItem(symbol: "magnifyingglass", title: L("day.nav.search"), help: L("memory.help")) { MemoryWindow.show() }
                    .background { if day { dayShortcut("f") { MemoryWindow.show() } } }
            }
            Spacer(minLength: 8)
            IntegrationHealthIcon()
            dayProblems
            if !VariantBadgeText.text.isEmpty { VariantBadge(text: VariantBadgeText.text) }
            Rectangle().fill(PN.C.text.opacity(0.1)).frame(height: 1).padding(.horizontal, 6).padding(.vertical, low ? 2 : 4)
            if acct.me?.showsConsole == true {
                let staff = acct.me?.staff == true
                if low { DayConsoleMore(open: on == .console, staff: staff) { dayGo(.console) } }
                else { DayConsoleRows(open: on == .console, staff: staff) { dayGo(.console) } }
            }
            DayRailItem(symbol: "slider.horizontal.3", title: L("day.nav.settings"), help: L("home.settings")) { SettingsWindow.show() }
        }
        .padding(.horizontal, 7).padding(.top, low ? 6 : 12).padding(.bottom, low ? 8 : 14)      // 82 points: "Налаштування" at its full size, with air on both sides
        .frame(width: 96)
    }

    /// A menu cannot carry its first item's shortcut while it is closed: an unseen button does.
    private func dayShortcut(_ key: KeyEquivalent, run: @escaping () -> Void) -> some View {
        Button("", action: run).keyboardShortcut(key, modifiers: .command).opacity(0).frame(width: 0, height: 0).accessibilityHidden(true)
    }

    /// A screen of the menu replaces the open one, so Back always leads to the day.
    private func dayGo(_ r: HomeNav.Route) { if nav.path != [r] { nav.path = [r] } }

    /// What needs the PM, as one sign with its count; the words are in its menu.
    @ViewBuilder private var dayProblems: some View {
        let ps = problems
        if !ps.isEmpty {
            Menu { ForEach(ps) { p in Button(p.text, action: p.run) } } label: {
                HStack(spacing: 5) { HomeDot(color: PN.C.notready, size: 8); Text("\(ps.count)").font(t.homeText(13, .semibold)) }
                    .foregroundStyle(PN.C.notreadyText).frame(width: 44, height: 28)
                    .background(PN.C.notready.opacity(0.14), in: Capsule()).contentShape(Capsule())
            }
            .menuStyle(.button).buttonStyle(.plain).menuIndicator(.hidden).fixedSize()
            .help(ps.map(\.text).joined(separator: "\n"))
            .accessibilityLabel(L("home.pill.n", ["n": "\(ps.count)"]))
        }
    }
}

// MARK: the day

extension HomeView {
    var dayHomeBody: some View { DayRoot(home: self).background(PN.C.surface2) }

    /// The first launch and a Mac without a calendar keep their own screens, on the card of the day.
    func dayPlain<V: View>(@ViewBuilder _ content: () -> V) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) { if bannersOn { banners }; content() }.frame(maxWidth: .infinity, alignment: .leading)
        }
        .background(PN.C.bg, in: RoundedRectangle(cornerRadius: t.radiusCard))
        .padding(.vertical, 12).padding(.trailing, 12)
    }
}

/// The day, or the preparation the PM opened: Expert takes the whole window, Quick stands in the place of the call's page.
struct DayRoot: View {
    let home: HomeView
    @ObservedObject private var prep = DayPrep.shared

    var body: some View {
        if let d = prep.draft { DayPrepRoot(home: home, draft: d).id(d.model.id) }
        else if home.firstLaunch { home.dayPlain { home.welcome } }
        else if !home.calendarOn { home.dayPlain { home.noCalendar } }
        else { DayBoard(home: home) }
    }
}

private struct DayPrepRoot: View {
    let home: HomeView
    @ObservedObject var draft: SheetDraft       // Quick or Expert is its own switch

    var body: some View {
        if draft.mode == .expert { DayExpert(draft: draft, banners: home.bannersOn ? AnyView(home.banners) : nil) }
        else if home.firstLaunch || !home.calendarOn { home.dayPlain { DayQuick(draft: draft, last: AnyView(EmptyView())).padding(12) } }
        else { DayBoard(home: home) }
    }
}

/// The time line on the left, the open call on the right.
struct DayBoard: View {
    let home: HomeView
    @ObservedObject private var m = DayModel.shared
    @ObservedObject private var cal = CalendarService.shared
    @ObservedObject private var series = CallSeriesStore.shared
    @ObservedObject private var prep = DayPrep.shared
    @Environment(\.pnTheme) private var t

    private var now: Date { home.now }

    var body: some View {
        let li = home.live ? home.liveInfo : nil
        let week = HomeView.shotState == "empty" && home.demo ? [] : m.rows(live: home.live, liveInfo: li)
        let on = Set(DayPlan.on(m.day, week.map(\.slot)).map(\.id))
        let rows = week.filter { on.contains($0.id) }
        let open = prep.draft == nil ? opened(rows) : rows.first(where: prep.isOf)
        GeometryReader { g in
            HStack(spacing: 12) {
                column(week, rows, open).frame(width: g.size.width < 1000 ? 260 : 340)
                stage(rows, open, li)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .background(PN.C.bg, in: RoundedRectangle(cornerRadius: t.radiusCard))
                    .clipShape(RoundedRectangle(cornerRadius: t.radiusCard))
            }
            .padding(.vertical, 12).padding(.trailing, 12).padding(.leading, 4)
        }
        .onAppear { m.load(force: true); m.colour(week.compactMap(\.project)) }
        .onChange(of: week.compactMap(\.project)) { _, p in m.colour(p) }
        .onReceive(cal.$events) { _ in DispatchQueue.main.async { m.load(force: true) } }
        .onChange(of: home.now) { m.load() }
    }

    // MARK: which call is open

    /// The one the PM clicked; the live one; today the next one; on another day the first one.
    private func opened(_ rows: [DayRow]) -> DayRow? {
        if let s = m.selected, let r = rows.first(where: { $0.id == s }) { return r }
        if let r = rows.first(where: \.live) { return r }
        guard ShotDemo.isToday(m.day) else { return rows.first }
        let ahead = rows.filter { $0.record == nil }
        return DayPlan.opening(ahead.map(\.slot), choices: m.choices, now: now).flatMap { id in rows.first { $0.id == id } }
    }

    private func over(_ r: DayRow) -> Bool { !r.live && (r.record != nil || r.slot.end <= now) }

    /// The calls that can still be joined; what is over does not compete with them.
    private func standing(_ r: DayRow, _ rows: [DayRow]) -> DayPlan.Standing {
        DayPlan.standing(r.slot, among: rows.filter { !over($0) }.map(\.slot), choices: m.choices)
    }

    // MARK: the time line

    private func column(_ week: [DayRow], _ rows: [DayRow], _ open: DayRow?) -> some View {
        VStack(spacing: 8) {
            HStack(spacing: 2) {
                Text(DayStrip.month(m.day)).font(t.homeText(14, .semibold)).foregroundStyle(PN.C.text).lineLimit(1).padding(.leading, 8)
                Spacer(minLength: 4)
                if !ShotDemo.isToday(m.day) { HomeLink(L("home.today"), size: 13) { m.today() }.padding(.trailing, 4) }
                HomeIconButton(symbol: "chevron.left", label: L("day.prevWeek")) { m.move(weeks: -1) }
                HomeIconButton(symbol: "chevron.right", label: L("day.nextWeek")) { m.move(weeks: 1) }
                CalendarRefreshButton(place: "home", shortcut: home.nav.path.isEmpty).frame(width: 32, height: 32)
            }
            DayStrip(days: DayPlan.strip(m.day, calls: week.map(\.slot)), day: m.day, dots: { d in
                let ids = DayPlan.on(d, week.map(\.slot)).map(\.id)
                return ids.map { id in m.colours.slot(week.first { $0.id == id }?.project) }
            }, open: { m.open($0) })
            DayTimeline(day: m.day, blocks: rows.map { block($0, rows, open) }, now: now, open: { r in if !prep.isOf(r) { prep.hide() }; m.selected = r.id },
                        menu: { r in AnyView(menu(r)) })
            if !home.hiddenNow.isEmpty {
                HStack(spacing: 8) {
                    Text(L("home.hiddenUndo", ["n": "\(home.hiddenNow.count)"])).font(t.homeText(12)).foregroundStyle(PN.C.text2).lineLimit(1)
                    HomeLink(L("ntask.undo"), size: 12) { home.undoHide() }
                }
            }
        }
    }

    private func block(_ r: DayRow, _ rows: [DayRow], _ open: DayRow?) -> DayBlock {
        let done = over(r)
        let st = home.state(of: r.ahead)
        var look = DayBlock.Look.ahead, mark = DayBlock.Mark.none
        var state = ""
        if r.live { mark = .live; state = L("home.live") }
        else if done {
            if r.record != nil { look = .over; mark = .tick; state = L("home.state.recorded") }
            else { look = .notMine; state = L("day.notRecorded.hint") }
        } else {
            if case .left = standing(r, rows) { look = .notMine; state = L("day.left") }
            else {
                if st == .ready { mark = .tick } else if st == .preparing || st == .queued { mark = .busy }
                state = st == .live ? L("home.hero.inProgress") : home.tag(r.ahead, st).1
            }
        }
        // while the PM is asked which call to join, all of them are marked: none is chosen yet
        var asked = false
        if let o = open, !done, !r.live, !over(o), !o.live, case .ask(let ids) = standing(o, rows) { asked = ids.contains(r.id) }
        let missed = done && r.record == nil        // grey like its card
        let hint = [times(r), r.projectName, HomeView.peopleLine(r.people), state].filter { !$0.isEmpty }.joined(separator: "\n")
        return DayBlock(row: r, colour: missed ? nil : m.colours.slot(r.project), look: look, mark: mark, selected: r.id == open?.id || asked, hint: hint)
    }

    private func times(_ r: DayRow) -> String { HomeView.hhmm(r.slot.start) + "-" + HomeView.hhmm(r.slot.end) }

    @ViewBuilder private func menu(_ r: DayRow) -> some View {
        if let rec = r.record {
            Button(L("home.hero.openCall")) { home.nav.open(.call(rec.file)) }
        } else if r.live {
            Button(L("menubar.showTips")) { home.app.showTips() }
        } else {
            Button(L("home.hero.openPage")) { home.openCall(r.ahead) }
            home.callMenuItems(r.ahead, home.state(of: r.ahead))
        }
    }

    // MARK: the open call

    private func stage(_ rows: [DayRow], _ open: DayRow?, _ li: HomeView.LiveInfo?) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                if home.bannersOn { home.banners.padding(.bottom, 12) }
                Group {
                    if let d = prep.draft {
                        DayQuick(draft: d, last: AnyView(VStack(alignment: .leading, spacing: 26) { if let last = open.flatMap(previous) { earlier(last) } }))
                    } else if let r = open {
                        if r.live, let li { liveCall(r, li) }
                        else if let rec = r.record { recorded(r, rec) }
                        else if over(r) { missed(r) }
                        else if case .ask(let ids) = standing(r, rows) { ask(rows.filter { $0.id == r.id || ids.contains($0.id) }, among: rows) }
                        else { ahead(r, rows) }
                    } else { nothing(rows) }
                }
                .padding(12)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .id(prep.draft?.model.id.uuidString ?? open?.id ?? "none")         // another call starts from its top
    }

    private func fill(_ r: DayRow) -> Color { DayInk.fill(m.colours.slot(r.project), t) }

    /// "Today, 15:00" and, when it is close, how soon.
    private func when(_ r: DayRow) -> some View {
        let mins = Int((r.slot.start.timeIntervalSince(now) / 60).rounded(.up))
        let day = ShotDemo.isToday(r.slot.start) ? L("home.today") : DayStrip.format(r.slot.start, "EEEE")
        let soon = !over(r) && mins > 0 && mins < 90 ? L("day.in", ["n": "\(mins)"]) : !over(r) && mins <= 0 ? L("day.begun") : ""
        let time = Text(day + ", " + HomeView.hhmm(r.slot.start)).monospacedDigit()
        return ViewThatFits(in: .horizontal) {       // no room: "in 35 min" goes, the time stays
            HStack(spacing: 10) {
                time
                if !soon.isEmpty { Text(soon).opacity(0.85) }
            }
            time
        }
        .help([DayStrip.full(r.slot.start), times(r), r.projectName, home.platform(r.event)].filter { !$0.isEmpty }.joined(separator: "\n"))
    }

    // MARK: ahead

    @ViewBuilder private func ahead(_ r: DayRow, _ rows: [DayRow]) -> some View {
        let a = r.ahead, st = home.state(of: a)
        let sheet = st == .ready ? r.model.flatMap { SheetCache.shared.cachedPath(for: $0) }.flatMap { SheetCache.shared.load($0) } : nil
        VStack(alignment: .leading, spacing: 0) {
            DayHero(fill: fill(r), title: r.title, text: line(r, st), people: r.people, titleHelp: L("home.openCall.help"), openTitle: { home.openCall(a) },
                    lead: { when(r) }, actions: { buttons(a, st) })
            content {
                if let sheet {
                    let check = sheet.blocks.filter(\.visible).flatMap(\.facts).filter { $0.status == .conflict || $0.status == .needsCheck }.map(\.text)
                    DayList(title: L("day.check"), lines: check, limit: 3)
                    DayList(title: L("day.ask"), lines: facts(sheet, .questions))
                    DayList(title: L("day.dontPromise"), lines: facts(sheet, .redLines))
                } else if let last = previous(r) {
                    earlier(last)
                }
                others(r, rows)
            }
        }
    }

    private func facts(_ s: MeetingSheet, _ type: BlockType) -> [String] {
        s.blocks.filter { $0.type == type && $0.visible }.flatMap(\.facts).filter { $0.status != .notFound && $0.supersededBy == nil }
            .map(\.text).filter { !$0.isEmpty }
    }

    /// One line only where the PM has to know something the buttons do not say.
    private func line(_ r: DayRow, _ st: CallState) -> String {
        switch st {
        case .failed, .noBrief: return home.briefLine(r.ahead, st)
        case .ready: return r.model.flatMap { Freshness.check($0) }.flatMap { $0.stale ? $0.line : nil } ?? ""
        default: return ""
        }
    }

    private func buttons(_ r: Ahead, _ st: CallState) -> some View {
        let a = home.heroActions(r, st)
        // the brief is already on this screen: Start comes first, the full brief second
        let swap = st == .ready
        return DayButtons {
            if swap {
                Button { a.secondRun() } label: { startLabel(a.second, busy: a.secondBusy) }
                    .buttonStyle(DayHeroButtonStyle(main: true)).keyboardShortcut(.defaultAction).disabled(a.secondBusy)
                Button(a.primary, action: a.run).buttonStyle(DayHeroButtonStyle())
            } else {
                if a.busy == nil {
                    Button(a.primary, action: a.run).buttonStyle(DayHeroButtonStyle(main: true)).keyboardShortcut(.defaultAction)
                } else {
                    Button(a.primary) {}.buttonStyle(DayHeroButtonStyle(main: true, progress: a.busy)).disabled(true)
                        .accessibilityAddTraits(.updatesFrequently)
                }
                Button { a.secondRun() } label: { startLabel(a.second, busy: a.secondBusy) }
                    .buttonStyle(DayHeroButtonStyle()).disabled(a.secondBusy)
            }
            CallLanguageHost(event: r.event, model: r.model) { codes, hint, pick in DayLanguageButton(codes: codes, hint: hint, pick: pick) }
            Menu { Button(L("home.hero.openPage")) { home.openCall(r) }; home.callMenuItems(r, st) } label: {
                Image(systemName: "ellipsis").font(.system(size: 15, weight: .semibold)).foregroundStyle(.white)
                    .frame(width: DayHeroButtonStyle.height, height: DayHeroButtonStyle.height)
                    .background(Color.white.opacity(0.17), in: RoundedRectangle(cornerRadius: t.radiusButton)).contentShape(Rectangle())
            }
            .menuStyle(.button).buttonStyle(.plain).menuIndicator(.hidden).fixedSize()
            .help(L("home.more")).accessibilityLabel(L("home.more"))
        }
    }

    @ViewBuilder private func startLabel(_ title: String, busy: Bool) -> some View {
        if busy { CallStartLabel(title: title, busy: true) } else { Text(title) }
    }

    /// The last recorded call of the same series.
    private func previous(_ r: DayRow) -> CallHistory.Record? {
        var names = Set([r.projectName])
        if let p = r.project { names.insert(String(p.drop { $0 != ":" }.dropFirst())) }
        return series.earlier(title: r.title, projects: names.filter { !$0.isEmpty }, before: min(r.slot.start, now)).first
    }

    @ViewBuilder private func earlier(_ rec: CallHistory.Record) -> some View {
        let o = home.outcomes.outcome(rec.file)
        let sum = home.outcomes.summary(rec.file) ?? ""
        let tasks = steps(o)
        if !sum.isEmpty || !tasks.isEmpty || !(o?.openQuestions ?? []).isEmpty {
            DayList(title: L("day.lastTime"), lines: sum.isEmpty ? [] : [sum], bullets: false)
            DayList(title: L("day.leftOpen"), lines: tasks + (o?.openQuestions ?? []))
            HomeLink(L("day.lastCall")) { home.nav.open(.call(rec.file)) }
        }
    }

    /// The calls next to this one after the choice; true = the PM joins that one, not this one.
    private func rivals(_ r: DayRow, _ rows: [DayRow]) -> ([String], Bool) {
        switch standing(r, rows) {
        case .joined(let ids): return (ids, false)
        case .left(let id): return ([id], true)
        default: return ([], false)
        }
    }

    /// The calls at the same time that the PM does not join: one row each, to change the choice.
    @ViewBuilder private func others(_ r: DayRow, _ rows: [DayRow]) -> some View {
        let (ids, left) = rivals(r, rows)
        ForEach(rows.filter { ids.contains($0.id) }) { o in
            HStack(spacing: 10) {
                RoundedRectangle(cornerRadius: 2).fill(DayInk.line(m.colours.slot(o.project), t)).frame(width: 4, height: 22)
                Text(L(left ? "day.youJoin" : "day.sameTime", ["title": o.title])).font(t.homeText(14)).foregroundStyle(PN.C.text2).lineLimit(1)
                Spacer(minLength: 8)
                HomeLink(L("day.swap")) { m.join(left ? r : o, among: rows) }.help(L("day.swap.help"))
            }
        }
    }

    // MARK: two at the same time

    private func ask(_ rows: [DayRow], among all: [DayRow]) -> some View {
        VStack(alignment: .leading, spacing: 16) {
            Text(L(rows.count == 2 ? "day.which.two" : "day.which.many")).font(t.homeDisplay(24, .bold)).foregroundStyle(PN.C.text)
                .fixedSize(horizontal: false, vertical: true).accessibilityAddTraits(.isHeader).padding(.horizontal, 18).padding(.top, 12)
            HStack(alignment: .top, spacing: 12) {
                ForEach(rows) { r in
                    VStack(alignment: .leading, spacing: 0) {
                        HStack { Text(times(r)).font(t.homeText(14, .semibold)).monospacedDigit(); Spacer(minLength: 4) }
                        Text(r.title).font(t.homeDisplay(22, .bold)).lineLimit(3).fixedSize(horizontal: false, vertical: true).padding(.top, 14)
                        Spacer(minLength: 18)
                        DayPeople(names: r.people, ground: fill(r)).padding(.bottom, 16)
                        Button(L("day.join")) { m.join(r, among: all) }.buttonStyle(DayHeroButtonStyle(main: true))
                            .accessibilityLabel(L("day.join") + ": " + r.title)
                    }
                    .foregroundStyle(.white).padding(18)
                    .frame(maxWidth: .infinity, minHeight: 230, maxHeight: .infinity, alignment: .topLeading)
                    .background(fill(r), in: RoundedRectangle(cornerRadius: t.radiusCard - 4))
                    .help([r.projectName, r.people.joined(separator: ", "), home.platform(r.event)].filter { !$0.isEmpty }.joined(separator: "\n"))
                }
            }
            .fixedSize(horizontal: false, vertical: true)
        }
    }

    // MARK: live, recorded, missed, nothing

    private func liveCall(_ r: DayRow, _ li: HomeView.LiveInfo) -> some View {
        DayHero(fill: fill(r), title: li.title, people: r.people, titleHelp: L("menubar.showTips"), openTitle: { home.app.showTips() }, lead: {
            HStack(spacing: 8) {
                Circle().fill(.white).frame(width: 9, height: 9)
                Text(li.waiting ? L("menubar.status.waiting") : L("home.hero.listening"))
                if let s = li.since, home.status.state == "recording" { Text(s, style: .timer).monospacedDigit() }
            }
            .help(li.meta + "\n" + li.briefText + li.counts)
        }, actions: {
            DayButtons {
                Button(L("menubar.showTips")) { home.app.showTips() }.buttonStyle(DayHeroButtonStyle(main: true)).keyboardShortcut(.defaultAction)
                if !li.preparing { Button(li.hasBrief ? L("home.hero.openSheet") : L("bb.prepareNow")) { li.hasBrief ? home.openReadySheet() : home.openLiveSheet() }.buttonStyle(DayHeroButtonStyle()) }
                Button(L("home.hero.endCall")) { home.endCall() }.buttonStyle(DayHeroButtonStyle())
            }
        })
    }

    private func recorded(_ r: DayRow, _ rec: CallHistory.Record) -> some View {
        let o = home.outcomes.outcome(rec.file)
        return VStack(alignment: .leading, spacing: 0) {
            DayHero(fill: fill(r), title: r.title, text: home.outcomes.summary(rec.file) ?? "", people: r.people, titleHelp: L("home.hero.openCall"),
                    openTitle: { home.nav.open(.call(rec.file)) }, lead: { when(r) }, actions: {
                DayButtons {
                    Button(L("home.hero.openCall")) { home.nav.open(.call(rec.file)) }.buttonStyle(DayHeroButtonStyle(main: true)).keyboardShortcut(.defaultAction)
                    if ModuleGate.allow("followup") {
                        Button(L("call.page.followup")) { FollowUpWindow.show(file: rec.file) }.buttonStyle(DayHeroButtonStyle())
                    }
                }
            })
            content {
                DayList(title: L("day.nextSteps"), lines: steps(o))
                DayList(title: L("day.page.decided"), lines: o?.decisions ?? [])
                DayList(title: L("day.page.open"), lines: o?.openQuestions ?? [])
                DayList(title: L("page.tab.risks"), lines: o?.risks ?? [])
            }
        }
    }

    /// What is promised: the PM's own, then the others' with their names.
    private func steps(_ o: CallOutcome?) -> [String] {
        guard let o else { return [] }
        return o.onMe.map { L("day.step", ["who": L("day.you"), "what": $0]) }
            + o.theirs.map { $0.who.isEmpty ? $0.what : L("day.step", ["who": $0.who, "what": $0.what]) }
    }

    private func missed(_ r: DayRow) -> some View {
        DayHero(fill: DayInk.fill(nil, t), title: r.title, text: L("home.missed.sub"), people: r.people, lead: { when(r) }, actions: {
            Button(L("home.empty.transcribe")) { TranscribeWindow.show() }.buttonStyle(DayHeroButtonStyle())
        })
    }

    private func nothing(_ rows: [DayRow]) -> some View {
        let today = ShotDemo.isToday(m.day)
        return VStack(alignment: .leading, spacing: 16) {
            Text(L(!rows.isEmpty ? "day.over" : today ? "day.free.today" : "day.free")).font(t.homeDisplay(34, .bold)).tracking(-0.7).foregroundStyle(PN.C.text)
                .accessibilityAddTraits(.isHeader)
            HStack(spacing: 10) {
                Button(L("home.startCallNow")) { home.newCallNow() }.buttonStyle(PNSolidButtonStyle(height: 44)).help("⌘N")
                Button(L("home.planCall")) { home.planCall() }.buttonStyle(DayQuietButtonStyle())
            }
            if rows.isEmpty && today { home.emptyWhy }
        }
        .padding(.horizontal, 24).padding(.vertical, 20)      // the edge of the text of a call's card
    }

    private func content<V: View>(@ViewBuilder _ v: () -> V) -> some View {
        VStack(alignment: .leading, spacing: 26, content: v).padding(.horizontal, 24).padding(.top, 26).padding(.bottom, 20)
            .frame(maxWidth: .infinity, alignment: .leading)
    }
}
