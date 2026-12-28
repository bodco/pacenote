// The preparation in the main window (style Daybook, owner 23.12.2026). Quick stands on the call's own page next to the
// day; Expert takes the whole window: Meeting, Sources, Sections on the left, the open one on the right, no calendar.
// Only the layout is here: the draft, the checks and the run are SheetDraft and SheetJob, the same as in the window the
// other styles open (MeetingSheetPrep.swift). During a call that window stays: it stands next to the tips.

import AppKit
import Combine
import SwiftUI
import UniformTypeIdentifiers
import LiveTipsCore

/// The preparation on screen, and the ones the PM left without closing (what was typed is there on return).
@MainActor
final class DayPrep: ObservableObject {
    static let shared = DayPrep()
    @Published private(set) var draft: SheetDraft?
    private var kept: [SheetDraft] = []
    private var ends: [UUID: AnyCancellable] = [:]

    static var inUse: Bool { PNThemeModel.shared.style == .daybook }

    static func same(_ a: StartCallModel, _ b: StartCallModel) -> Bool {
        if a.id == b.id { return true }
        guard let e = a.calEventID, !e.isEmpty else { return false }
        return e == b.calEventID
    }

    func isOf(_ r: DayRow) -> Bool {
        guard let m = draft?.model else { return false }
        return r.model?.id == m.id || r.event?.has(m.calEventID) == true
    }

    func show(_ d: SheetDraft) {
        for old in kept where old !== d && Self.same(old.model, d.model) { drop(old) }
        if !kept.contains(where: { $0 === d }) { kept.append(d) }
        // a finished preparation gives way to the call's page, where the brief is
        ends[d.model.id] = d.$job.compactMap { $0 }.map { $0.$done }.switchToLatest().filter { $0 }.receive(on: DispatchQueue.main)
            .sink { [weak self, weak d] _ in if let d { self?.finished(d) } }
        draft = d
        HomeNav.shared.path = []
        DayModel.shared.reveal(d.model)
        if let app = NSApp.delegate as? AppDelegate { HomeWindow.show(delegate: app) }
    }

    /// Get ready on a call whose preparation was left open: it comes back as it was, with Home in front.
    func reopen(for m: StartCallModel) -> NSWindow? {
        guard Self.inUse, let d = kept.last(where: { Self.same($0.model, m) }) else { return nil }
        show(d)
        return HomeWindow.window
    }

    /// Plan a call again: the planned call that was left open and is not in the day yet, instead of a second empty one.
    func reopenUnsaved() -> Bool {
        guard Self.inUse, let d = kept.last(where: { $0.model.calEventID == nil && !UpNext.shared.contains($0.model) }) else { return false }
        show(d)
        return true
    }

    /// Another call or the day itself is opened; a running preparation goes on and says when it is ready.
    func hide() {
        if let j = draft?.job, !j.done, j.failed == nil { j.notifyWhenDone = true }
        draft = nil
    }

    func close(_ m: StartCallModel) {
        for d in kept where Self.same(d.model, m) { drop(d) }
    }

    private func drop(_ d: SheetDraft) {
        kept.removeAll { $0 === d }
        ends[d.model.id] = nil
        if draft === d { draft = nil }
    }

    private func finished(_ d: SheetDraft) {
        let shown = draft === d
        drop(d)
        if shown { DayModel.shared.reveal(d.model) }
    }
}

// MARK: parts

extension View {
    /// A field of Daybook: a quiet plate without a frame.
    func dayField(height: CGFloat = 40, onPlate: Bool = false, top: Bool = false) -> some View { modifier(DayFieldPlate(height: height, onPlate: onPlate, top: top)) }
}

private struct DayFieldPlate: ViewModifier {
    let height: CGFloat
    let onPlate: Bool          // the field stands on a plate itself: it takes the ground of the card
    let top: Bool              // a field of several lines starts from its top
    @Environment(\.pnTheme) private var t
    func body(content: Content) -> some View {
        content.textFieldStyle(.plain).font(t.homeText(15)).foregroundStyle(PN.C.text)
            .padding(.horizontal, 12).padding(.vertical, top ? 11 : 4).frame(minHeight: height, alignment: top ? .topLeading : .leading)
            .background(onPlate ? PN.C.bg : PN.C.surface2, in: RoundedRectangle(cornerRadius: t.radiusField))
    }
}

/// What a field asks for, quieter than what is typed in it.
@MainActor func dayPrompt(_ s: String) -> Text { Text(s).foregroundColor(PN.C.text3) }

/// The day and the time as a field of Daybook; a click opens the calendar and the clock.
private struct DayWhen: View {
    @Binding var date: Date
    @State private var open = false

    var body: some View {
        Button { open = true } label: { Text(DayStrip.format(date, "dMMMyyyyHHmm")).monospacedDigit().lineLimit(1).fixedSize().dayField().contentShape(Rectangle()) }
            .buttonStyle(.plain).accessibilityLabel(L("sheet.ui.s1.when") + ": " + DayStrip.full(date))
            .popover(isPresented: $open, arrowEdge: .bottom) {
                DatePicker("", selection: $date).datePickerStyle(.graphical).labelsHidden().tint(PN.C.accent).padding(16)
            }
    }
}

/// The look of a chip: a plate with a name and, when something is wrong, what.
struct DayChipLabel: View {
    let text: String
    var bad = ""
    var on = false
    var quiet = false
    var menu = false
    @Environment(\.pnTheme) private var t
    static let height: CGFloat = 36

    var body: some View {
        HStack(spacing: 7) {
            Text(text).font(t.homeText(14, on ? .semibold : .regular)).lineLimit(1).truncationMode(.middle)
                .foregroundStyle(on ? PN.C.bg : quiet ? PN.C.text3 : PN.C.text).frame(maxWidth: 260).fixedSize(horizontal: true, vertical: false)
            if !bad.isEmpty { Text(bad).font(t.homeText(14, .semibold)).foregroundStyle(PN.C.notreadyText).lineLimit(1).fixedSize() }
            if menu { Image(systemName: "chevron.down").font(.system(size: 10, weight: .semibold)).foregroundStyle(PN.C.text3) }
        }
        .padding(.horizontal, 13).frame(height: Self.height)
        .background(on ? PN.C.text : bad.isEmpty ? PN.C.surface2 : PN.C.notready.opacity(0.12), in: RoundedRectangle(cornerRadius: t.radiusField))
        .contentShape(Rectangle())
    }
}

/// A chip that opens a list.
struct DayChipMenu<Items: View>: View {
    let text: String
    var bad = ""
    let label: String
    @ViewBuilder let items: () -> Items
    var body: some View {
        DayMenu { items() } label: { DayChipLabel(text: text, bad: bad, menu: true) }
            .menuStyle(.button).buttonStyle(.plain).menuIndicator(.hidden).fixedSize().help(label).accessibilityLabel(label + ": " + text + " " + bad)
    }
}

/// Quick and Expert in words in Daybook: the Ukrainian texts keep the English names for the other styles.
@MainActor func dayMode(_ s: String) -> String {
    guard PNThemeModel.shared.style == .daybook, L10n.lang == "uk" else { return s }
    return s.replacingOccurrences(of: "Quick", with: "Швидко").replacingOccurrences(of: "Expert", with: "Детально")
}

/// Quick | Expert.
struct DayPrepSwitch: View {
    @ObservedObject var draft: SheetDraft
    var wide = false
    @Environment(\.pnTheme) private var t

    var body: some View {
        HStack(spacing: 3) {
            part(.quick, dayMode(L("sheet.ui.quick")))
            part(.expert, dayMode(L("sheet.ui.expert"))).help(dayMode(L("sheet.ui.expertAll.help")))
        }
        .padding(3).background(PN.C.text.opacity(0.08), in: RoundedRectangle(cornerRadius: t.radiusField + 3))
        .fixedSize(horizontal: !wide, vertical: true)
    }

    private func part(_ m: SheetMode, _ title: String) -> some View {
        let on = draft.mode == m
        return Button {
            if m == .expert { guard ModuleGate.allow("meeting_sheet", "expert") else { return } }
            draft.mode = m
        } label: {
            Text(title).font(t.homeText(14, on ? .semibold : .regular)).foregroundStyle(on ? PN.C.text : PN.C.text2).lineLimit(1)
                .padding(.horizontal, 15).frame(maxWidth: wide ? .infinity : nil).frame(height: 32)
                .background(on ? PN.C.bg : .clear, in: RoundedRectangle(cornerRadius: t.radiusField)).contentShape(Rectangle())
        }
        .buttonStyle(.plain).accessibilityAddTraits(on ? [.isButton, .isSelected] : [.isButton])
    }
}

struct DayHead: View {
    let text: String
    @Environment(\.pnTheme) private var t
    var body: some View { Text(text).font(t.homeText(15, .semibold)).foregroundStyle(PN.C.text).accessibilityAddTraits(.isHeader) }
}

/// What both ways need: the state of the setup in words, and the one check before the run.
@MainActor
extension SheetDraft {
    static let badAccess = ["denied", "unsupported"]
    var dayBad: [DraftSource] { sources.filter { $0.checked && Self.badAccess.contains($0.access) } }
    var dayTokens: Int { sources.filter(\.checked).compactMap(\.tokens).reduce(0, +) }
    var dayRoom: Int { max(1, SheetRoutes.window(route) - 12_000) }
    var dayPeople: Int { ours.count + theirs.count }
    var dayTooMuch: Bool { size.map { $0.state == .tooMuch } ?? (dayTokens > dayRoom) }
    var dayBlocked: Bool { SheetRoutes.problem(route) != nil || (mode == .quick && checking) || (size?.state == .tooMuch && plan.isEmpty) }

    func dayRun() {
        model.adoptStartLanguages()   // PB-315
        Task { if let e = await build() { note = e } }
    }

    func dayBind(_ id: String) -> Binding<DraftSource> {
        Binding(get: { self.sources.first { $0.id == id } ?? DraftSource(type: "text", title: "") },
                set: { v in if let i = self.sources.firstIndex(where: { $0.id == id }) { self.sources[i] = v } })
    }

    func daySetProject(_ target: String) {
        model.target = target; model.applyProjectDefaults(); note = ""; needsProject = false
        DayModel.shared.colour([target])
        objectWillChange.send()
    }
}

/// The projects to choose from, for a menu.
private struct DayProjectItems: View {
    let draft: SheetDraft
    var body: some View {
        let reg = draft.model.registry
        ForEach(reg.workspaces, id: \.name) { w in Button(w.name) { draft.daySetProject("workspace:" + w.name) } }
        ForEach(reg.projects.filter { $0.status != "archived" }, id: \.slug) { p in Button(p.name) { draft.daySetProject("project:" + p.slug) } }
    }
}

// MARK: the coloured head with the run

struct DayPrepHero: View {
    @ObservedObject var draft: SheetDraft
    @ObservedObject var model: StartCallModel
    @ObservedObject private var day = DayModel.shared
    @ObservedObject private var ready = CallReadyState.shared
    @ObservedObject private var callStart = CallStartState.shared
    @ObservedObject private var runner = SheetRunner.shared
    @Environment(\.pnTheme) private var t

    init(draft: SheetDraft) { self.draft = draft; self.model = draft.model }

    var body: some View {
        DayHero(fill: DayInk.fill(day.colours.slot(model.target.isEmpty ? nil : model.target), t), title: model.effectiveTitle,
                people: (draft.ours.filter { !$0.you } + draft.theirs).map(\.name), lead: { when }, actions: {
            if let j = draft.job { DayPrepRunning(job: j) { p in buttons(j, p) } } else { buttons(nil, nil) }
        })
        .onAppear { day.colour([model.target]) }
    }

    private var when: some View {
        let mins = Int((model.callDate.timeIntervalSince(ShotDemo.now) / 60).rounded(.up))
        let d = ShotDemo.isToday(model.callDate) ? L("home.today") : DayStrip.format(model.callDate, "EEEE")
        return HStack(spacing: 10) {
            Text(d + ", " + HomeView.hhmm(model.callDate)).monospacedDigit()
            if mins > 0 && mins < 90 { Text(L("day.in", ["n": "\(mins)"])).opacity(0.85) }
        }
        .help([DayStrip.full(model.callDate), model.target.isEmpty ? "" : model.targetName].filter { !$0.isEmpty }.joined(separator: "\n"))
    }

    private func buttons(_ job: SheetJob?, _ progress: Double?) -> some View {
        let stopped = job != nil && (job?.failed != nil || runner.pendingSwitch?.callID == model.id)
        return DayButtons {
            if job == nil {
                DayRunButton(draft: draft, style: .hero)
            } else if !stopped {
                Button(L("home.check.preparing", ["p": "\(Int((progress ?? 0) * 100))"])) {}
                    .buttonStyle(DayHeroButtonStyle(main: true, progress: progress ?? 0)).disabled(true).accessibilityAddTraits(.updatesFrequently)
            }
            Button(action: start) {
                if callStart.starting != nil { CallStartLabel(title: L("home.startCall"), busy: true) } else { Text(L("home.startCall")) }
            }
            .buttonStyle(DayHeroButtonStyle()).disabled(ready.blocked || callStart.starting != nil).help(L("sheet.ui.startWithout"))
            DayLanguageButton(codes: model.startLanguages, hint: model.languageHint) { draft.setCallLanguages($0) }
            DayMenu {
                if let j = job, !stopped {
                    Button(L("call.stop")) { j.stop() }
                    Button(L("sheet.ui.build.closeNotify")) { DayPrep.shared.hide() }
                    Divider()
                }
                Button(L("common.save"), action: save)
                Button(L("home.hero.openPage")) { DayPrep.shared.hide(); UpcomingPages.open(model) }
                Divider()
                Button(L("day.prep.close")) { SheetPrepWindow.close(model) }.disabled(job != nil && !stopped)
            } label: {
                Image(systemName: "ellipsis").font(.system(size: 15, weight: .semibold)).foregroundStyle(.white)
                    .frame(width: DayHeroButtonStyle.height, height: DayHeroButtonStyle.height)
                    .background(Color.white.opacity(0.17), in: RoundedRectangle(cornerRadius: t.radiusButton)).contentShape(Rectangle())
            }
            .menuStyle(.button).buttonStyle(.plain).menuIndicator(.hidden).fixedSize().help(L("home.more")).accessibilityLabel(L("home.more"))
        }
    }

    /// The call stays in the day without a preparation.
    private func save() {
        guard !model.target.isEmpty else { draft.note = L("call.needProject"); return }
        UpNext.shared.save(model)
        SheetPrepWindow.close(model)
        DayModel.shared.reveal(model)
    }

    private func start() {
        guard let app = NSApp.delegate as? AppDelegate else { return }
        model.useDefaultTargetIfEmpty()
        model.startFrom = "sheet"           // PB-89: call_started.from
        if app.callIsLive { UpNext.shared.save(model); app.confirmSwitch(to: model, on: HomeWindow.window); return }
        app.launchAsync(model) { e in if let e { draft.note = e } else { SheetPrepWindow.close(model) } }     // PB-99
    }
}

/// Follows a running preparation, so that the head shows how much is done.
private struct DayPrepRunning<V: View>: View {
    @ObservedObject var job: SheetJob
    @ViewBuilder let content: (Double) -> V
    var body: some View { content(job.progress) }
}

/// The Prepare button: one piece of code for the coloured head and the end of Quick (PB-457).
/// Only the head's one is the default button (Return).
struct DayRunButton: View {
    enum Style { case hero, bottom }
    @ObservedObject var draft: SheetDraft
    let style: Style
    var pressed: () -> Void = {}

    var body: some View {
        let run = Button(L("day.prep.run")) { draft.dayRun(); pressed() }
        Group {
            if style == .hero { run.buttonStyle(DayHeroButtonStyle(main: true)).keyboardShortcut(.defaultAction) }
            else { run.buttonStyle(PNSolidButtonStyle(height: 44)) }
        }
        .disabled(draft.dayBlocked).help(L("sheet.ui.quick.prepareBrief", ["n": "\(draft.estimateSeconds)"]))
    }
}

/// What stands in the way, in words with its fix; nothing when all is well.
struct DayPrepNotes: View {
    @ObservedObject var draft: SheetDraft
    @Environment(\.pnTheme) private var t

    var body: some View {
        let route = SheetRoutes.problem(draft.route)
        let much = draft.mode == .quick && draft.dayTooMuch
        VStack(alignment: .leading, spacing: 10) {
            NoCreditWarnings()       // PB-132
            CallReadyBanner()        // 0.24.1 (F6)
            if let route {
                line(route) {
                    // never switched silently: the other way is offered, the person decides
                    if let alt = SheetRoutes.firstReady(), alt != draft.route {
                        Button(L("sheet.ui.route.useOther", ["route": AIRoute.name(alt)])) { draft.route = alt }.buttonStyle(.pnSecondary)
                    }
                    Button(L("common.openSettings")) { SettingsWindow.show(tab: "ai") }.buttonStyle(.pnTertiary)
                }
            }
            if much {
                line(L("sheet.ui.size.tooMuch")) {
                    Button(L("sheet.ui.fix")) {
                        guard ModuleGate.allow("meeting_sheet", "expert") else { return }
                        draft.step = 4; draft.mode = .expert
                    }.buttonStyle(.pnSecondary)
                }
            }
            if !draft.note.isEmpty { line(draft.note) { EmptyView() } }
            if SystemProbe.isHelperError(draft.note) { CopyDiagnosticsButton() }     // PB-243
            if EngineGate.isSentence(draft.note) { InstallComponentsButton() }      // PB-430
            SheetNoProjectOffer(draft: draft)
        }
    }

    private func line<V: View>(_ s: String, @ViewBuilder _ fix: () -> V) -> some View {
        HStack(alignment: .center, spacing: 10) {
            Text(s).font(t.homeText(14, .semibold)).foregroundStyle(PN.C.notreadyText).fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 8)
            fix()
        }
    }
}

// MARK: Quick

/// On the call's own page: one field, what Pacenote reads, and the call in a row of chips.
struct DayQuick: View {
    @ObservedObject var draft: SheetDraft
    @ObservedObject var model: StartCallModel
    let last: AnyView
    @ObservedObject private var lib = SheetLibrary.shared
    @State private var opened: String?
    @State private var link = ""
    @State private var fromBottom = false          // PB-457: the run was started at the bottom
    @Environment(\.pnTheme) private var t

    init(draft: SheetDraft, last: AnyView) { self.draft = draft; self.model = draft.model; self.last = last }

    var body: some View {
        ScrollViewReader { proxy in
            VStack(alignment: .leading, spacing: 0) {
                DayPrepHero(draft: draft)
                VStack(alignment: .leading, spacing: 26) {
                    DayPrepNotes(draft: draft).id("day.prep.notes")
                    if let j = draft.job {
                        SheetBuildProgress(draft: draft, job: j, head: false)
                            .onReceive(j.$failed.dropFirst()) { if $0 != nil { showMessage(proxy) } }
                    } else { form; last; DayRunButton(draft: draft, style: .bottom) { fromBottom = true; showMessage(proxy) } }
                }
                .padding(.horizontal, 24).padding(.top, 10).padding(.bottom, 20)
            }
            .onChange(of: draft.note) { if !draft.note.isEmpty { showMessage(proxy) } }
        }
        .modifier(SheetPrepLife(draft: draft))
        .trackScreen("sheet_quick")
    }

    /// A message that follows a press of the bottom Prepare comes into view; the head's one is already there.
    private func showMessage(_ proxy: ScrollViewProxy) {
        guard fromBottom else { return }
        withAnimation { proxy.scrollTo("day.prep.notes", anchor: .top) }
    }

    @ViewBuilder private var form: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 12) { DayHead(text: L("day.prep.matters")); Spacer(minLength: 8); DayPrepSwitch(draft: draft) }
            WhatMattersField(model: model, draft: draft, showLabel: false)
            ForEach(draft.linksInText, id: \.self) { l in SheetLinkSuggestion(draft: draft, link: l) }
        }
        VStack(alignment: .leading, spacing: 10) {
            DayHead(text: L("day.prep.reads"))
            FlowLayout(spacing: 8, lineSpacing: 8) {
                ForEach(draft.sources.filter { $0.parentURI == nil }) { s in source(s) }
                addSource
            }
        }
        VStack(alignment: .leading, spacing: 10) {
            DayHead(text: L("day.prep.call"))
            FlowLayout(spacing: 8, lineSpacing: 8) {
                DayChipMenu(text: model.target.isEmpty ? "" : model.targetName, bad: model.target.isEmpty ? L("call.chooseProject") : "", label: L("sheet.ui.s1.project")) {
                    DayProjectItems(draft: draft)
                }
                DayChipMenu(text: draft.preset?.name ?? draft.presetID, label: L("day.prep.kind")) {
                    ForEach(lib.presets.filter { !$0.mine }) { p in Button(p.name) { draft.pickPreset(p.id) } }
                    let mine = lib.presets.filter(\.mine)
                    if !mine.isEmpty { Section(L("sheet.ui.s1.myPresets")) { ForEach(mine) { p in Button(p.name) { draft.pickPreset(p.id) } } } }
                }
                chip("people", L("day.prep.nPeople", ["n": "\(draft.dayPeople)"]), help: (draft.ours + draft.theirs).map(\.name).joined(separator: "\n")) {
                    SheetPeopleView(draft: draft, head: false).frame(width: 560)
                }
                chip("name", L("day.prep.nameTime"), help: model.effectiveTitle) {
                    VStack(alignment: .leading, spacing: 12) {
                        TextField("", text: $model.title, prompt: Text("")).modifier(DaySetEmptyHint(text: model.effectiveTitle, empty: model.title.isEmpty, side: .leading)).dayField().accessibilityLabel(L("sheet.ui.s1.name"))
                        DatePicker("", selection: $model.callDate).datePickerStyle(.field).labelsHidden().controlSize(.large).frame(height: 40).accessibilityLabel(L("sheet.ui.s1.when"))
                    }
                    .frame(width: 360)
                }
            }
        }
    }

    private func isOpen(_ id: String) -> Binding<Bool> { Binding(get: { opened == id }, set: { if !$0 && opened == id { opened = nil } }) }

    private func chip<V: View>(_ id: String, _ text: String, bad: String = "", quiet: Bool = false, help: String, @ViewBuilder _ content: @escaping () -> V) -> some View {
        Button { opened = id } label: { DayChipLabel(text: text, bad: bad, quiet: quiet) }
            .buttonStyle(.plain).help(help)
            .popover(isPresented: isOpen(id), arrowEdge: .bottom) { content().padding(18) }
    }

    private func source(_ s: DraftSource) -> some View {
        let bad = s.checked && SheetDraft.badAccess.contains(s.access)
        var lines: [String] = []
        if let r = s.reason { lines.append(r) }
        if let n = s.tokens { lines.append("~" + SheetLabels.tokens(n)) }
        lines += s.why
        let hint: String = lines.filter { !$0.isEmpty }.joined(separator: "\n")
        return chip(s.id, s.title, bad: bad ? SheetLabels.access(source: s) : "", quiet: !s.checked, help: hint.isEmpty ? s.title : hint) {
            ScrollView { SheetDraftSourceRow(draft: draft, source: draft.dayBind(s.id)) }.frame(width: 520).frame(maxHeight: 460).fixedSize(horizontal: false, vertical: true)
        }
    }

    private var addSource: some View {
        Button { opened = "+" } label: {
            Image(systemName: "plus").font(.system(size: 13, weight: .semibold)).foregroundStyle(PN.C.text)
                .frame(width: DayChipLabel.height, height: DayChipLabel.height)
                .background(PN.C.surface2, in: RoundedRectangle(cornerRadius: t.radiusField)).contentShape(Rectangle())
        }
        .buttonStyle(.plain).help(L("day.prep.addSource")).accessibilityLabel(L("day.prep.addSource"))
        .popover(isPresented: isOpen("+"), arrowEdge: .bottom) {
            VStack(alignment: .leading, spacing: 12) {
                HStack(spacing: 8) {
                    TextField("", text: $link, prompt: Text("")).modifier(DaySetEmptyHint(text: L("ea.s3.pastePh"), empty: link.isEmpty, side: .leading)).dayField().onSubmit(add)
                    Button(L("sheet.ui.add"), action: add).buttonStyle(PNSolidButtonStyle(height: 40)).disabled(link.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                }
                Button(L("sheet.ui.s3.choose")) { opened = nil; draft.chooseFiles() }.buttonStyle(.pnSecondary)
            }
            .frame(width: 420).padding(18)
        }
    }

    private func add() { draft.add(pasted: link); link = ""; opened = nil }
}

// MARK: Expert

/// The whole window for one call: what to set up on the left, the open part on the right.
struct DayExpert: View {
    @ObservedObject var draft: SheetDraft
    @ObservedObject var model: StartCallModel
    let banners: AnyView?
    @Environment(\.pnTheme) private var t

    init(draft: SheetDraft, banners: AnyView?) { self.draft = draft; self.model = draft.model; self.banners = banners }

    /// The parts by the steps of SheetDraft (2 sections, 3 sources, 4 size), in the order they are filled in.
    static let order = [1, 3, 2]
    private var step: Int { draft.step == 5 ? 1 : draft.step }

    static func name(_ step: Int) -> String {
        L(step == 1 ? "day.prep.meeting" : step == 3 ? "day.prep.sources" : "day.prep.sections")
    }

    var body: some View {
        GeometryReader { g in
            HStack(spacing: 12) {
                list.frame(width: g.size.width < 1000 ? 196 : 224)
                ScrollView {
                    VStack(alignment: .leading, spacing: 0) {
                        if let banners { banners.padding(.bottom, 12) }
                        DayPrepHero(draft: draft)
                        VStack(alignment: .leading, spacing: 26) {
                            DayPrepNotes(draft: draft)
                            if let j = draft.job { SheetBuildProgress(draft: draft, job: j, head: false) } else { pane; foot }
                        }
                        .padding(.horizontal, 24).padding(.top, 10).padding(.bottom, 20)
                    }
                    .padding(12).frame(maxWidth: 1100, alignment: .leading).frame(maxWidth: .infinity)
                }
                .id(draft.job == nil ? step : 0)         // another part starts from its top
                .background(PN.C.bg, in: RoundedRectangle(cornerRadius: t.radiusCard))
                .clipShape(RoundedRectangle(cornerRadius: t.radiusCard))
            }
            .padding(.vertical, 12).padding(.trailing, 12).padding(.leading, 4)
        }
        .modifier(SheetPrepLife(draft: draft))
        .task(id: draft.sources.map { "\($0.id)\($0.checked)\($0.tokens ?? 0)" }.joined()) {
            // the size follows the sources, once they are quiet for a second
            try? await Task.sleep(nanoseconds: 1_000_000_000)
            if !Task.isCancelled, !SheetShots.active, draft.job == nil { draft.checkSize() }
        }
        .trackScreen("sheet_expert", sub: "\(draft.step)")
    }

    // MARK: the left list

    private var list: some View {
        VStack(alignment: .leading, spacing: 6) {
            Button { DayPrep.shared.hide() } label: {
                HStack(spacing: 5) { Image(systemName: "chevron.left").font(.system(size: 12, weight: .semibold)); Text(L("day.nav")).font(t.homeText(14, .semibold)) }
                    .foregroundStyle(PN.C.text2).padding(.horizontal, 8).frame(height: 32).contentShape(Rectangle())
            }
            .buttonStyle(.plain).keyboardShortcut(.cancelAction).help(L("day.prep.back"))
            DayPrepSwitch(draft: draft, wide: true).padding(.bottom, 10)
            let bad = draft.dayBad.count
            let kind: String = draft.preset?.name ?? draft.presetID
            let people: String = L("day.prep.nPeople", ["n": "\(draft.dayPeople)"]).lowercased()
            row(1, "person", "\(kind), \(people)", bad: model.target.isEmpty ? L("call.chooseProject") : "")
            row(3, "folder", L("day.prep.nRead", ["n": "\(draft.sources.filter(\.checked).count)"]), bad: bad > 0 ? L("day.prep.nBad", ["n": "\(bad)"]) : "")
            row(2, "text.alignleft", L("day.prep.nSections", ["n": "\(draft.blocks.filter { $0.visible && !DaySectionsPane.fixed.contains($0.type) }.count)"]))
            Spacer(minLength: 12)
            size
        }
    }

    private func go(_ n: Int) {
        draft.step = n
        if n == 3, draft.candidates.isEmpty { draft.loadCandidates() }
    }

    private func row(_ n: Int, _ symbol: String, _ sub: String, bad: String = "") -> some View {
        let on = step == n
        return Button { go(n) } label: {
            HStack(spacing: 12) {
                Image(systemName: symbol).font(.system(size: 15, weight: .medium)).frame(width: 20)
                VStack(alignment: .leading, spacing: 2) {
                    Text(Self.name(n)).font(t.homeText(15, on ? .semibold : .regular)).foregroundStyle(PN.C.text)
                    Text(bad.isEmpty ? sub : bad).font(t.homeText(13, bad.isEmpty ? .regular : .semibold))
                        .foregroundStyle(bad.isEmpty ? PN.C.text2 : PN.C.notreadyText).lineLimit(1)
                }
                Spacer(minLength: 0)
            }
            .foregroundStyle(PN.C.text2)
            .padding(.horizontal, 14).frame(height: 62).frame(maxWidth: .infinity, alignment: .leading)
            .background(on ? PN.C.bg : .clear, in: RoundedRectangle(cornerRadius: t.radiusButton)).contentShape(Rectangle())
        }
        .buttonStyle(.plain).disabled(draft.job != nil).accessibilityAddTraits(on ? [.isButton, .isSelected] : [.isButton])
    }

    /// How much there is to read against one reading; when it is too much, what to do about it.
    private var size: some View {
        let much = draft.dayTooMuch, share = min(1, Double(draft.size?.totalTokens ?? draft.dayTokens) / Double(draft.dayRoom))
        let gemini = AIRoute.gemini
        return VStack(alignment: .leading, spacing: 8) {
            Button { draft.step = 4 } label: {
                VStack(alignment: .leading, spacing: 8) {
                    GeometryReader { g in
                        ZStack(alignment: .leading) {
                            Capsule().fill(PN.C.text.opacity(0.1))
                            Capsule().fill(much ? PN.C.notready : PN.C.text2).frame(width: max(6, g.size.width * share))
                        }
                    }
                    .frame(height: 6)
                    Text(L(much ? "sheet.ui.size.tooMuch" : "sheet.ui.size.fits")).font(t.homeText(13, much ? .semibold : .regular))
                        .foregroundStyle(much ? PN.C.notreadyText : PN.C.text2).fixedSize(horizontal: false, vertical: true)
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain).help(L("sheet.quick.runsOn", ["route": AIRoute.name(draft.route)]) + "\n" + L("sheet.ui.s4.sub"))
            if much {
                choice("passes", on: draft.plan == "passes") { draft.plan = "passes" }
                choice("compress", on: draft.plan == "compress") { draft.plan = "compress" }
                if SheetRoutes.ready(gemini) && gemini != draft.route {
                    choice("bigger", on: false, ["route": AIRoute.name(gemini)]) { draft.route = gemini; draft.plan = "one"; draft.checkSize() }
                }
            }
        }
        .padding(.horizontal, 10).padding(.bottom, 8)
        .disabled(draft.job != nil)
    }

    private func choice(_ k: String, on: Bool, _ args: [String: String] = [:], run: @escaping () -> Void) -> some View {
        Button(action: run) {
            Text(L("sheet.ui.s4.opt." + k, args)).font(t.homeText(13, on ? .semibold : .regular)).foregroundStyle(on ? PN.C.bg : PN.C.text)
                .lineLimit(2).multilineTextAlignment(.leading).padding(.horizontal, 12).padding(.vertical, 8)
                .frame(maxWidth: .infinity, minHeight: 36, alignment: .leading)
                .background(on ? PN.C.text : PN.C.bg, in: RoundedRectangle(cornerRadius: t.radiusField)).contentShape(Rectangle())
        }
        .buttonStyle(.plain).help(L("sheet.ui.s4.opt." + k + ".sub", args)).accessibilityAddTraits(on ? [.isButton, .isSelected] : [.isButton])
    }

    // MARK: the open part and the way on

    @ViewBuilder private var pane: some View {
        switch step {
        case 2: DaySectionsPane(draft: draft)
        case 3: DaySourcesPane(draft: draft)
        case 4: SheetSizeStep(draft: draft)
        default: DayMeetingPane(draft: draft)
        }
    }

    /// The next part by name; after the last one, and after the size, the run itself.
    @ViewBuilder private var foot: some View {
        let i = Self.order.firstIndex(of: step)
        HStack(spacing: 10) {
            if let i, i + 1 < Self.order.count {
                Button(L("day.prep.next", ["name": Self.name(Self.order[i + 1])])) { go(Self.order[i + 1]) }.buttonStyle(PNSolidButtonStyle(height: 44))
            } else {
                Button(L("day.prep.run")) { draft.dayRun() }.buttonStyle(PNSolidButtonStyle(height: 44)).disabled(draft.dayBlocked)
            }
        }
        .padding(.top, 4)
    }
}

// MARK: Meeting

struct DayMeetingPane: View {
    @ObservedObject var draft: SheetDraft
    @ObservedObject var model: StartCallModel
    @ObservedObject private var lib = SheetLibrary.shared
    @Environment(\.pnTheme) private var t

    init(draft: SheetDraft) { self.draft = draft; self.model = draft.model }

    var body: some View {
        VStack(alignment: .leading, spacing: 26) {
            VStack(alignment: .leading, spacing: 10) {
                DayHead(text: L("day.prep.kind")).help(L("sheet.ui.s1.kindSub"))
                FlowLayout(spacing: 8, lineSpacing: 8) {
                    ForEach(presets) { p in kindChip(p) }
                }
            }
            VStack(alignment: .leading, spacing: 10) {
                DayHead(text: L("day.prep.matters"))
                WhatMattersField(model: model, draft: draft, showLabel: false)
                ForEach(draft.linksInText, id: \.self) { l in SheetLinkSuggestion(draft: draft, link: l) }
            }
            SheetPeopleView(draft: draft, head: false)
            VStack(alignment: .leading, spacing: 14) {
                // PB-435: Meeting name keeps at least DayMeetingPane.nameMinWidth; when When does not fit beside it, When goes on its own row
                ViewThatFits(in: .horizontal) {
                    HStack(alignment: .top, spacing: 14) {
                        nameField.frame(minWidth: Self.nameMinWidth)
                        whenField
                    }
                    VStack(alignment: .leading, spacing: 14) {
                        nameField
                        whenField
                    }
                }
                FlowLayout(spacing: 14, lineSpacing: 14) {
                    field(L("sheet.ui.s1.project")) {
                        DayChipMenu(text: model.target.isEmpty ? "" : model.targetName, bad: model.target.isEmpty ? L("call.chooseProject") : "", label: L("sheet.ui.s1.project")) {
                            DayProjectItems(draft: draft)
                        }
                    }
                    // PB-381 (owner 24.12): always shown, every language of the list; the default is the call's first language
                    field(L("sheet.ui.s1.language")) {
                        LanguageOneButton(code: draft.language, call: draft.callLanguages, label: L("sheet.ui.s1.language")) { draft.outputLanguage = $0 }
                    }
                    field(L("sheet.ui.s1.remind")) {
                        DayChipMenu(text: remind(draft.remind), label: L("sheet.ui.s1.remind")) {
                            ForEach([30, 60, 0] + ([0, 30, 60].contains(draft.remind) ? [] : [draft.remind]), id: \.self) { n in Button(remind(n)) { draft.remind = n } }
                        }
                    }
                    if model.calEventID != nil {
                        field(L("sheet.ui.s1.fromCalendar")) {
                            Toggle("", isOn: $draft.withEvent).toggleStyle(.switch).tint(PN.C.accent).labelsHidden().frame(height: DayChipLabel.height)
                                .help(L(draft.withEvent ? "sheet.ui.s1.event" : "sheet.ui.s1.noEventNote")).accessibilityLabel(L("sheet.ui.s1.fromCalendar"))
                        }
                    }
                }
            }
        }
    }

    /// The shared kinds, then the PM's own.
    private var presets: [SheetPresetInfo] {
        let shared = lib.presets.filter { !$0.mine }, mine = lib.presets.filter { $0.mine }
        return shared + mine
    }

    private func kindChip(_ p: SheetPresetInfo) -> some View {
        let on = draft.presetID == p.id
        return Button { draft.pickPreset(p.id) } label: { DayChipLabel(text: p.name, on: on) }
            .buttonStyle(.plain).help(kindHint(p)).accessibilityAddTraits(on ? [.isButton, .isSelected] : [.isButton])
    }

    private func kindHint(_ p: SheetPresetInfo) -> String {
        var lines: [String] = []
        if p.mine { lines.append(L("sheet.ui.s1.myPresets")) }
        lines.append(L("sheet.ui.s1.blocks", ["n": "\(p.blocks.count)"]))
        if draft.presetSuggested, draft.presetID == p.id { lines.append(L("sheet.ui.s1.suggested", ["name": p.name])) }
        return lines.joined(separator: "\n")
    }

    private func field<V: View>(_ name: String, @ViewBuilder _ v: () -> V) -> some View {
        VStack(alignment: .leading, spacing: 6) { Text(name).font(t.homeText(13)).foregroundStyle(PN.C.text2); v() }
    }

    /// PB-435: the least width Meeting name gets beside When (a few words); with less room When takes its own row.
    static let nameMinWidth: CGFloat = 200

    private var nameField: some View {
        field(L("sheet.ui.s1.name")) { TextField("", text: $model.title, prompt: Text("")).modifier(DaySetEmptyHint(text: model.effectiveTitle, empty: model.title.isEmpty, side: .leading)).dayField().accessibilityLabel(L("sheet.ui.s1.name")) }
    }

    private var whenField: some View {
        field(L("sheet.ui.s1.when")) { DayWhen(date: $model.callDate) }.fixedSize()
    }


    private func remind(_ n: Int) -> String {
        n == 0 ? L("sheet.ui.remind.off") : n == 30 ? L("sheet.ui.remind.30") : n == 60 ? L("sheet.ui.remind.60") : L("sheet.ui.remind.n", ["n": "\(n)"])
    }
}

// MARK: Sources

struct DaySourcesPane: View {
    @ObservedObject var draft: SheetDraft
    @State private var paste = ""
    @State private var dropping = false
    @State private var all = false
    @Environment(\.pnTheme) private var t

    /// What did not open stands first; the pages of a website stay under it.
    private var ordered: [String] {
        let tops = draft.sources.filter { $0.parentURI == nil }
        let bad = Set(draft.dayBad.map(\.id))
        let sorted = tops.filter { bad.contains($0.id) } + tops.filter { !bad.contains($0.id) }
        var ids: [String] = []
        for s in sorted {
            ids.append(s.id)
            if let u = s.uri { for p in draft.sources where p.parentURI == u { ids.append(p.id) } }
        }
        return ids + draft.sources.map(\.id).filter { !ids.contains($0) }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 26) {
            VStack(alignment: .leading, spacing: 10) {
                HStack(spacing: 8) {
                    TextField("", text: $paste, prompt: Text("")).modifier(DaySetEmptyHint(text: L("day.prep.paste"), empty: paste.isEmpty, side: .leading)).dayField(height: 44).onSubmit(add).accessibilityLabel(L("day.prep.paste"))
                        .overlay(RoundedRectangle(cornerRadius: t.radiusField).strokeBorder(dropping ? PN.C.accent : .clear, lineWidth: 2))
                        .help(["files", "folders", "google", "notion", "web", "linkedin", "text"].map { L("sheet.ui.s3.can." + $0) }.joined(separator: "\n"))
                    if !paste.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                        Button(L("sheet.ui.add"), action: add).buttonStyle(PNSolidButtonStyle(height: 44))
                    }
                    Button(L("sheet.ui.s3.choose")) { draft.chooseFiles() }.buttonStyle(DayQuietButtonStyle())
                }
                ForEach(draft.linksInText, id: \.self) { l in SheetLinkSuggestion(draft: draft, link: l) }
                VStack(alignment: .leading, spacing: 6) {
                    ForEach(ordered, id: \.self) { id in SheetDraftSourceRow(draft: draft, source: draft.dayBind(id)) }
                }
                if draft.checking { HStack(spacing: 6) { PNSpinner(size: 16); Text(L("common.checking")).font(t.homeText(13)).foregroundStyle(PN.C.text2) } }
                if draft.sources.isEmpty { Text(L("ea.s3.none")).font(t.homeText(14)).foregroundStyle(PN.C.text2) }
            }
            if draft.evidenceOn { SheetEvidencePreviewRow(draft: draft) }      // PB-53 G3
            ForEach(draft.sources.filter { ["linkedin", "linkedin_manual"].contains($0.type) }) { s in SheetLinkedInCard(draft: draft, source: draft.dayBind(s.id)) }
            folder
        }
        .contentShape(Rectangle())
        .onDrop(of: [UTType.fileURL], isTargeted: $dropping) { items in
            for it in items {
                _ = it.loadObject(ofClass: URL.self) { u, _ in
                    guard let u else { return }
                    DispatchQueue.main.async { MainActor.assumeIsolated { draft.add(paths: [u.path]) } }
                }
            }
            return true
        }
        .onAppear {
            if draft.candidates.isEmpty { draft.loadCandidates() }
            if draft.evidence == nil { draft.loadEvidence() }
        }
    }

    private func add() { draft.add(pasted: paste); paste = "" }

    private func candidate(_ c: DraftSource) -> some View {
        let name: String = L("sheet.ui.add") + ": " + c.title
        return Button { draft.take(candidate: c.id) } label: {
            HStack(spacing: 12) {
                Text(c.title).font(t.homeText(15)).foregroundStyle(PN.C.text).lineLimit(1).truncationMode(.middle)
                Spacer(minLength: 8)
                Text(c.why.first ?? "").font(t.homeText(13)).foregroundStyle(PN.C.text2).lineLimit(1)
                Image(systemName: "plus").font(.system(size: 13, weight: .semibold)).foregroundStyle(PN.C.text2).frame(width: 28)
            }
            .frame(height: 40).contentShape(Rectangle())
        }
        .buttonStyle(.plain).accessibilityLabel(name).help(candidateHint(c))
    }

    private func candidateHint(_ c: DraftSource) -> String {
        var lines: [String] = []
        if let p = c.path ?? c.uri { lines.append(p) }
        if let a = c.anchor { lines.append(a) }
        lines += c.why
        if let n = c.tokens { lines.append("~" + SheetLabels.tokens(n)) }
        return lines.filter { !$0.isEmpty }.joined(separator: "\n")
    }

    /// The files of the project that may fit; each is taken by its own plus.
    @ViewBuilder private var folder: some View {
        let list = all ? draft.candidates : Array(draft.candidates.prefix(6))
        if !list.isEmpty {
            VStack(alignment: .leading, spacing: 4) {
                DayHead(text: L("day.prep.folder")).padding(.bottom, 4).help([draft.candidateNote, L("ea.s3.never")].filter { !$0.isEmpty }.joined(separator: "\n"))
                ForEach(list) { c in candidate(c) }
                if !all && draft.candidates.count > list.count { HomeLink(L("day.more", ["n": "\(draft.candidates.count - list.count)"])) { all = true } }
            }
        } else if !draft.candidateNote.isEmpty {
            Text(draft.candidateNote).font(t.homeText(13)).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true)
            if EngineGate.isSentence(draft.candidateNote) { InstallComponentsButton() }      // PB-430
        }
    }
}

// MARK: Sections

/// The sections of the brief as tiles: a click sets one up, a drag changes the order, a plus adds one.
struct DaySectionsPane: View {
    @ObservedObject var draft: SheetDraft
    @ObservedObject private var lib = SheetLibrary.shared
    @State private var opened: String?
    @State private var target: String?
    @Environment(\.pnTheme) private var t

    static let fixed: Set<String> = ["header", "my_focus"]      // always there; My focus has its own plate below
    private let columns = [GridItem(.adaptive(minimum: 250), spacing: 8, alignment: .top)]
    private var shown: [DraftBlock] { draft.blocks.filter { $0.visible && !Self.fixed.contains($0.type) } }

    var body: some View {
        let hidden = draft.blocks.filter { !$0.visible && !Self.fixed.contains($0.type) }
        // Verbatim and custom sections are the PM's own: they are added below, several per call
        let free = BlockType.known.map(\.rawValue).filter { k in
            !Self.fixed.contains(k) && k != BlockType.verbatim.rawValue && k != BlockType.custom.rawValue && !draft.blocks.contains { $0.type == k }
        }
        VStack(alignment: .leading, spacing: 26) {
            VStack(alignment: .leading, spacing: 10) {
                DayHead(text: L("day.prep.inBrief")).help(L("day.prep.sectionHint"))
                LazyVGrid(columns: columns, alignment: .leading, spacing: 8) { ForEach(shown) { b in tile(b) } }
            }
            if !hidden.isEmpty || !free.isEmpty {
                VStack(alignment: .leading, spacing: 10) {
                    DayHead(text: L("day.prep.canAdd"))
                    LazyVGrid(columns: columns, alignment: .leading, spacing: 8) {
                        ForEach(hidden) { b in more(b.title, lib.blockFields[b.type] ?? "") { set(b.id) { $0.visible = true } } }
                        ForEach(free, id: \.self) { k in
                            more(lib.title(k), lib.blockFields[k] ?? "") {
                                draft.blocks.append(DraftBlock(type: k, title: lib.title(k), method: k == "qualification" ? draft.qualificationMethod() : nil))   // PB-111
                            }
                        }
                    }
                }
            }
            SheetBlocksStep(draft: draft, extras: true, added: { id in DispatchQueue.main.async { opened = id } })
        }
    }

    private func set(_ id: String, _ change: (inout DraftBlock) -> Void) {
        if let i = draft.blocks.firstIndex(where: { $0.id == id }) { change(&draft.blocks[i]) }
    }

    private func bind(_ id: String) -> Binding<DraftBlock> {
        Binding(get: { draft.blocks.first { $0.id == id } ?? DraftBlock(type: "", title: "") }, set: { v in set(id) { $0 = v } })
    }

    private func needsSource(_ b: DraftBlock) -> Bool {
        b.type == BlockType.verbatim.rawValue ? b.verbatim?.source == nil : b.type == BlockType.custom.rawValue && SheetBlocksStep.customNeedsSource(b.custom ?? SheetCustom())
    }

    private func tile(_ b: DraftBlock) -> some View {
        let shape = RoundedRectangle(cornerRadius: t.radiusField)
        let missing = needsSource(b)
        return Button { opened = b.id } label: {
            HStack(spacing: 8) {
                Text(b.title).font(t.homeText(15, .semibold)).foregroundStyle(PN.C.text).lineLimit(1)
                Spacer(minLength: 4)
                if missing { Text(L("day.prep.noText")).font(t.homeText(13, .semibold)).foregroundStyle(PN.C.notreadyText).lineLimit(1) }
                else if b.onlyIfData { Text(L("day.prep.ifFound")).font(t.homeText(13)).foregroundStyle(PN.C.text2).lineLimit(1) }
            }
            .padding(.horizontal, 14).frame(height: 46).frame(maxWidth: .infinity)
            .background(PN.C.surface2, in: shape)
            .overlay(shape.strokeBorder(target == b.id ? PN.C.accent : .clear, lineWidth: 2)).contentShape(Rectangle())
        }
        .buttonStyle(.plain).help((lib.blockFields[b.type].map { $0 + "\n" } ?? "") + L("day.prep.sectionHint"))
        .draggable(b.id)
        .dropDestination(for: String.self) { items, _ in
            defer { target = nil }
            return items.first.map { move($0, to: b.id) } ?? false
        } isTargeted: { on in
            if on { target = b.id } else if target == b.id { target = nil }
        }
        .contextMenu {
            Button(L("day.prep.earlier")) { shift(b.id, -1) }.disabled(shown.first?.id == b.id)
            Button(L("day.prep.later")) { shift(b.id, 1) }.disabled(shown.last?.id == b.id)
            Button(L("sheet.ui.s2.hide")) { set(b.id) { $0.visible = false } }
        }
        .popover(isPresented: Binding(get: { opened == b.id }, set: { if !$0 && opened == b.id { opened = nil } }), arrowEdge: .bottom) { settings(b) }
    }

    @ViewBuilder private func settings(_ b: DraftBlock) -> some View {
        let remove: () -> Void = { opened = nil; draft.blocks.removeAll { $0.id == b.id } }
        if b.type == BlockType.verbatim.rawValue { SheetVerbatimSettings(draft: draft, block: bind(b.id), remove: remove) }          // PB-102
        else if b.type == BlockType.custom.rawValue { SheetCustomBlockSettings(draft: draft, block: bind(b.id), remove: remove) }     // PB-101
        else {
            VStack(alignment: .leading, spacing: 14) {
                Text(b.title).font(t.homeText(17, .semibold)).foregroundStyle(PN.C.text)
                if let f = lib.blockFields[b.type], !f.isEmpty { Text(f).font(t.homeText(14)).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true) }
                if b.type == "qualification" {
                    let now = SalesMethods.shared.label(draft.qualificationMethod(preset: b.method))
                    if draft.methodLocked { Text(now).font(t.homeText(14)).foregroundStyle(PN.C.text2).help(L("sheet.ui.method.live")) }      // PB-111
                    else {
                        DayChipMenu(text: now, label: b.title) {
                            ForEach(lib.methods, id: \.self) { k in Button(SalesMethods.shared.label(k)) { draft.setQualificationMethod(k, block: b.id) } }
                        }
                        .onAppear { SalesMethods.shared.load() }
                    }
                }
                Toggle(L("sheet.ui.s2.onlyIfData"), isOn: bind(b.id).onlyIfData).toggleStyle(.pnCheckbox).font(t.homeText(14)).help(L("sheet.ui.s2.onlyIfDataHelp"))
                HStack(spacing: 8) {
                    Button(L("day.prep.earlier")) { shift(b.id, -1) }.buttonStyle(.pnSecondary).disabled(shown.first?.id == b.id)
                    Button(L("day.prep.later")) { shift(b.id, 1) }.buttonStyle(.pnSecondary).disabled(shown.last?.id == b.id)
                    Spacer(minLength: 8)
                    Button(L("sheet.ui.s2.hide")) { opened = nil; set(b.id) { $0.visible = false } }.buttonStyle(.pnSecondary)
                }
            }
            .padding(18).frame(width: 420)
        }
    }

    private func more(_ title: String, _ what: String, run: @escaping () -> Void) -> some View {
        Button(action: run) {
            HStack(spacing: 8) {
                Text(title).font(t.homeText(15)).foregroundStyle(PN.C.text2).lineLimit(1)
                Spacer(minLength: 4)
                Image(systemName: "plus").font(.system(size: 13, weight: .semibold)).foregroundStyle(PN.C.text2)
            }
            .padding(.horizontal, 14).frame(height: 46).frame(maxWidth: .infinity)
            .overlay(RoundedRectangle(cornerRadius: t.radiusField).strokeBorder(PN.C.field, style: StrokeStyle(lineWidth: 1, dash: [4, 3]))).contentShape(Rectangle())
        }
        .buttonStyle(.plain).help(what.isEmpty ? title : what).accessibilityLabel(L("sheet.ui.add") + ": " + title)
    }

    private func shift(_ id: String, _ by: Int) {
        let ids = shown.map(\.id)
        guard let i = ids.firstIndex(of: id), ids.indices.contains(i + by) else { return }
        _ = move(id, to: ids[i + by])
    }

    /// Puts a section in another one's place; hidden and fixed sections keep theirs.
    private func move(_ id: String, to other: String) -> Bool {
        let ids = shown.map(\.id)
        guard id != other, let from = ids.firstIndex(of: id), let to = ids.firstIndex(of: other) else { return false }
        var next = ids
        next.remove(at: from); next.insert(id, at: to)
        let by = Dictionary(draft.blocks.map { ($0.id, $0) }, uniquingKeysWith: { a, _ in a })
        let slots = draft.blocks.indices.filter { ids.contains(draft.blocks[$0].id) }
        var b = draft.blocks
        for (k, slot) in slots.enumerated() where k < next.count { if let x = by[next[k]] { b[slot] = x } }
        draft.blocks = b
        return true
    }
}
