// The page of a past call in the style Daybook: the coloured head, the notes on the left, the conversation on the right and,
// where the call was recorded, the player under both. A click on a note's time or on a line shows the words and plays from
// there. The state, the loading and every action are CallPageView's and TranscriptView's (CallPage.swift); what the notes do
// not show stands behind "..." and the quiet links under them.

import AVFoundation
import Combine
import SwiftUI
import LiveTipsCore

// MARK: the place in the call

/// Where the player is, apart from DayCallPlayer: only the bar is drawn again four times a second.
@MainActor
final class DayPlayClock: ObservableObject {
    @Published var at: Double = 0
}

/// The place in the call that the notes, the conversation and the recording share.
@MainActor
final class DayCallPlayer: ObservableObject {
    struct Jump: Equatable { let line: Int; let n: Int }
    /// The line that is said now, or the one a note opened.
    @Published private(set) var line: Int?
    /// A line to bring on screen.
    @Published private(set) var jump: Jump?
    @Published private(set) var axis = CallAxis()
    @Published private(set) var playing = false
    @Published private(set) var rate: Float = 1
    @Published private(set) var video = false
    /// A call is recorded: nothing plays, a note only shows its words.
    @Published private(set) var hold = RecordingPlayback.Hold(callRunning: CallEngine.shared.isRunning)
    let clock = DayPlayClock()
    /// The comments and "Who can open it" of this call. Apart from the player: only the views that show them are drawn again.
    let share = DayCallShare()
    /// The lines on screen: the conversation follows the player only while the PM has not scrolled away from it.
    var visible = Set<Int>()

    private struct Part { let path: String; let started: Date; let seconds: Double; let video: Bool }
    private var parts: [Part] = []
    private var times: [String] = []
    private var player: AVPlayer?
    private var part = -1
    private var ticker: Any?
    private var ended: NSObjectProtocol?
    private var wanted: String?          // a time asked for before the lines were read
    private var loadN = 0
    private var heard = Set<AnyCancellable>()

    var hasRecording: Bool { !axis.parts.isEmpty }
    /// A click on a line or on a note plays.
    var plays: Bool { hasRecording && !hold.on }

    init() {
        let hub = NotificationCenter.default
        // every start of a call goes through CallEngine.beginCommit, which posts this before the recorder runs
        hub.publisher(for: CallEngine.callStarting).sink { [weak self] _ in
            MainActor.assumeIsolated {
                self?.pause()
                self?.hold.starting()
                DispatchQueue.main.async { MainActor.assumeIsolated { self?.settle() } }       // the recorder could not start
            }
        }.store(in: &heard)
        hub.publisher(for: CallEngine.callSaved).merge(with: hub.publisher(for: CallEngine.callEnded)).receive(on: DispatchQueue.main).sink { [weak self] _ in
            MainActor.assumeIsolated { self?.settle() }
        }.store(in: &heard)
    }

    private func settle() { hold.settle(callRunning: CallEngine.shared.isRunning) }

    // The conversations opened last: a page opened again has its lines with the first frame, before the files are read.
    private static var kept: [(file: String, lines: CallSpeakers)] = []
    static func known(_ file: String) -> CallSpeakers? { kept.first { $0.file == file }?.lines }
    static func keep(_ s: CallSpeakers, _ file: String) {
        kept.removeAll { $0.file == file }
        if !s.lines.isEmpty { kept.insert((file, s), at: 0) }
        if kept.count > 6 { kept.removeLast() }
    }

    func setLines(_ t: [String]) {
        guard t != times else { return }
        times = t
        rebuild()
        if let w = wanted, !t.isEmpty { wanted = nil; open(w) }
    }

    /// The parts that are on disk, looked for off the main thread.
    func setRecording(_ meta: RecordingMeta?, file: String) {
        loadN += 1
        let n = loadN, found = meta?.parts ?? [], folder = RecordingFiles.folder(transcript: file)
        guard !found.isEmpty else { if !parts.isEmpty { stop(); parts = []; rebuild() }; return }
        BackgroundIO.workQueue.async {
            let here = found.map { (p: $0, path: (folder as NSString).appendingPathComponent($0.file)) }
                .filter { $0.p.seconds > 0 && FileManager.default.fileExists(atPath: $0.path) }
                .map { Part(path: $0.path, started: $0.p.started, seconds: $0.p.seconds, video: $0.p.kind == "video") }
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    guard n == self.loadN, here.map(\.path) != self.parts.map(\.path) || here.map(\.seconds) != self.parts.map(\.seconds) else { return }
                    self.stop()
                    self.parts = here
                    self.video = here.contains { $0.video }
                    self.rebuild()
                }
            }
        }
    }

    private func rebuild() {
        axis = CallAxis(lines: times, parts: parts.map { (clock: CallAxis.clock($0.started), seconds: $0.seconds) })
        if let l = line, l >= times.count { line = nil }
    }

    // MARK: go

    /// A time of the notes ("10:06:29").
    func open(_ clock: String) {
        guard !times.isEmpty else { wanted = clock; return }
        guard let x = axis.at(clock), let l = axis.line(from: x) else { return }
        go(to: l)
        jump = Jump(line: l, n: (jump?.n ?? 0) + 1)
    }

    /// Shows a line as the current one and plays from it.
    func go(to l: Int) {
        guard axis.lines.indices.contains(l) else { return }
        line = l
        if hasRecording, let x = axis.lines[l] { seek(x, play: true) }
    }

    /// The line a time of the notes stands for (the row of the note is marked together with it).
    func lineOf(_ clock: String) -> Int? { clock.isEmpty ? nil : axis.at(clock).flatMap { axis.line(from: $0) } }

    func label(_ clock: String) -> String {
        guard !clock.isEmpty, !times.isEmpty, let x = axis.at(clock) else { return "" }
        return CallAxis.text(x)
    }

    // MARK: play

    func toggle() {
        if playing { pause(); return }
        seek(clock.at >= axis.length - 0.5 ? 0 : clock.at, play: true)
    }

    func pause() { player?.pause(); playing = false }

    func setRate(_ r: Float) {
        rate = r
        if playing { player?.rate = r }
    }

    func seek(_ x: Double, play: Bool) {
        guard let p = axis.place(x), parts.indices.contains(p.part) else { pause(); clock.at = min(max(0, x), axis.length); return }
        if p.part != part || player == nil { load(p.part) }
        clock.at = axis.parts[p.part].start + p.seconds
        player?.seek(to: CMTime(seconds: p.seconds, preferredTimescale: 600), toleranceBefore: .zero, toleranceAfter: .zero)
        guard play else { return }
        if hold.allows(callRunning: CallEngine.shared.isRunning) { player?.rate = rate; playing = true } else { pause() }
    }

    /// The bar was moved: the line under the new place is the current one.
    func moved(to x: Double) {
        seek(x, play: playing)
        line = axis.line(during: clock.at)
        if let l = line { jump = Jump(line: l, n: (jump?.n ?? 0) + 1) }
    }

    /// The part with the picture that is playing now, for the window with the video.
    var videoPath: String? {
        (parts.indices.contains(part) && parts[part].video ? parts[part] : parts.first { $0.video })?.path
    }

    private func load(_ i: Int) {
        drop()
        let p = AVPlayer(url: URL(fileURLWithPath: parts[i].path))
        p.actionAtItemEnd = .pause
        player = p; part = i
        ticker = p.addPeriodicTimeObserver(forInterval: CMTime(value: 1, timescale: 4), queue: .main) { [weak self] at in
            MainActor.assumeIsolated { self?.tick(at.seconds) }
        }
        ended = NotificationCenter.default.addObserver(forName: .AVPlayerItemDidPlayToEndTime, object: p.currentItem, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.next() }
        }
    }

    private func tick(_ s: Double) {
        guard playing, axis.parts.indices.contains(part), s.isFinite else { return }
        clock.at = axis.parts[part].start + s
        let l = axis.line(during: clock.at)
        guard l != line else { return }
        let follow = line.map { visible.contains($0) } ?? true
        line = l
        if follow, let l { jump = Jump(line: l, n: (jump?.n ?? 0) + 1) }
    }

    private func next() {
        guard playing else { return }
        if part + 1 < parts.count, axis.parts.indices.contains(part + 1) { seek(axis.parts[part + 1].start, play: true) }
        else { playing = false; clock.at = axis.length }
    }

    private func drop() {
        player?.pause()
        if let t = ticker { player?.removeTimeObserver(t) }
        if let e = ended { NotificationCenter.default.removeObserver(e) }
        ticker = nil; ended = nil; player = nil; part = -1
    }

    /// The page closed: no sound goes on without it.
    func stop() { drop(); playing = false }
}

// MARK: the page

extension CallPageView {
    @ViewBuilder func dayPage(_ o: CallOutcome, _ agenda: [(text: String, state: String)], _ proj: Project?, _ ws: Workspace?) -> some View {
        GeometryReader { g in
            let wide = g.size.width >= 760
            VStack(alignment: .leading, spacing: 0) {
                dayBack
                dayHead(o, proj).padding(.horizontal, 12)
                if !wide { daySwitch.padding(.horizontal, 12).padding(.top, 12) }
                // both stay in place in a narrow window too: the notes and the player read the lines of the conversation, and
                // the search and the place in it are kept
                let sides = wide ? AnyLayout(HStackLayout(alignment: .top, spacing: 20)) : AnyLayout(ZStackLayout(alignment: .top))
                sides {
                    dayLeft(o, agenda, proj, ws).frame(maxWidth: .infinity).modifier(DaySide(shown: wide || !dayTalk))
                    dayRight.frame(maxWidth: .infinity).modifier(DaySide(shown: wide || dayTalk))
                }
                .padding(.horizontal, 12).padding(.top, 14)
                .frame(maxHeight: .infinity)
                if player.hasRecording { DayPlayerBar(player: player, clock: player.clock).padding(.horizontal, 12).padding(.top, 8).padding(.bottom, 12) }
            }
            .frame(width: g.size.width, height: g.size.height, alignment: .topLeading)
        }
        .background(PN.C.bg, in: RoundedRectangle(cornerRadius: t.radiusCard))
        .clipShape(RoundedRectangle(cornerRadius: t.radiusCard))
        .padding(.vertical, 12).padding(.trailing, 12).padding(.leading, 4)
        .background(PN.C.surface2)
        .background { DayOwnReader(file: file, share: player.share) }
        .environment(\.pageFlat, true).environment(\.pageWide, false).environment(\.pageDay, dayInside(o))
        .onAppear {
            if let k = record.flatMap({ DayModel.projectKey($0) }) { DayModel.shared.colour([k]) }
            dayRecording()
            dayTranscriptAsked()
        }
        .onChange(of: page.recordingMeta) { dayRecording() }
        .onChange(of: page.recordingOnDisk) { dayRecording() }
        .onChange(of: tab) { dayTranscriptAsked() }
        .onDisappear { player.stop() }
    }

    /// The name over an inner page.
    private func dayPlace(_ o: CallOutcome) -> String {
        tab == "followup" ? L("page.tab.followup") : dayPlaces(o).first { $0.0 == tab }?.1 ?? ""
    }

    private func dayInside(_ o: CallOutcome) -> PageDay {
        let p = player
        return PageDay(title: dayPlace(o), clock: { p.label($0) })
    }

    private func dayRecording() {
        let live = CallRecorder.shared.isActive && CallRecorder.shared.transcript == file
        player.setRecording(live || !page.recordingOnDisk ? nil : page.recordingMeta, file: file)
    }

    /// The other pages' links "open the transcript there" (a time of a topic, an analysis quote): here it is on screen already.
    private func dayTranscriptAsked() {
        guard tab == "transcript" else { return }
        let at = transcriptAt
        transcriptAt = nil
        tab = "summary"
        dayTalk = true
        if let at { player.open(at) }
    }

    /// A time of the notes was clicked.
    private func dayOpen(_ clock: String) { dayTalk = true; player.open(clock) }

    // MARK: head

    private var dayBack: some View {
        let title = nav.path.count > 1 ? nav.backTitle(at: nav.path.count - 1) : PastCallsView.dayName(DayModel.shared.picked ?? ShotDemo.now)
        return Button { nav.back() } label: {
            HStack(spacing: 5) {
                Image(systemName: "chevron.left").font(.system(size: 12, weight: .semibold))
                Text(title).font(t.homeText(14, .semibold)).lineLimit(1)
            }
            .foregroundStyle(PN.C.text2).padding(.horizontal, 12).frame(height: 40).contentShape(Rectangle())
        }
        .buttonStyle(.plain).keyboardShortcut("[", modifiers: .command).help(L("day.page.back.help")).padding(.leading, 8)
        .background {
            Button("") { tab = "followup"; dayTalk = false }.keyboardShortcut("i", modifiers: [.command, .option])
                .frame(width: 0, height: 0).opacity(0).accessibilityHidden(true)
        }
    }

    private var dayWhen: String {
        guard let r = record else { return "" }
        // a call without its end written (it was cut off): as long as its recording or its last words
        let known = r.minutes ?? r.end.map { $0.timeIntervalSince(r.start) / 60 }
        let heard = max(player.axis.length, player.axis.lines.compactMap { $0 }.max() ?? 0) / 60
        let length: Double? = known ?? (heard >= 1 ? heard : nil)
        let end = r.end ?? length.map { r.start.addingTimeInterval($0 * 60) }
        let hours = end.map { L("day.page.to", ["from": HomeView.hhmm(r.start), "till": HomeView.hhmm($0)]) } ?? HomeView.hhmm(r.start)
        let mins = length.map { L("call.page.minutes", ["n": "\(max(1, Int($0.rounded())))"]) } ?? ""
        return [PastCallsView.dayName(r.start), hours, mins].filter { !$0.isEmpty }.joined(separator: " · ")
    }

    private func dayHead(_ o: CallOutcome, _ proj: Project?) -> some View {
        let key = record.flatMap { DayModel.projectKey($0) }
        let fill = DayInk.fill(DayModel.shared.colours.slot(key), t)
        let (kind, tag) = callTag(o)
        return DayCallHead(fill: fill, when: dayWhen, title: Self.title(file), hint: proj?.name ?? record?.project ?? "", people: attendees,
                           warning: kind == .notReady ? tag : "", openWarning: { tab = "details"; dayTalk = false }) {
            Button(L("page.fu.review")) { tab = "followup"; dayTalk = false }
                .buttonStyle(DayHeroButtonStyle(main: true)).help(L("day.page.followup.help"))
            dayShare
            DayAccessButton(share: player.share)
            // PB-130: only on the page of the call that can be continued (refreshed every 2 s)
            HStack(spacing: 0) {
                TimelineView(.periodic(from: .now, by: 2)) { _ in
                    if let c = CallEngine.shared.continueOffer(page: file, cleanup: false) {
                        Button(MenuBarPanel.continueTitle(c)) { (NSApp.delegate as? AppDelegate)?.continueCall() }
                            .buttonStyle(DayHeroButtonStyle()).disabled(!MenuBarPanel.continueReady(c)).help(CallEngine.shared.continueTooltip())
                            .padding(.trailing, 10)
                    }
                }
                dayMore(o, proj)
            }
        }
    }

    private var dayShare: some View {
        Menu {
            Button(L("day.page.share.copy")) { copyMeeting() }.disabled(page.meeting?.isEmpty ?? true)
            Button(L("day.page.share.file")) { exportOpen = true; tab = "summary"; dayTalk = false }
        } label: { Text(copied ? L("page.mn.copied") : L("day.page.share")) }
            .menuStyle(.button).buttonStyle(DayHeroButtonStyle()).menuIndicator(.hidden).fixedSize()
    }

    private func dayMore(_ o: CallOutcome, _ proj: Project?) -> some View {
        Menu {
            ForEach(dayPlaces(o), id: \.0) { k, name in Button(name) { tab = k; dayTalk = false } }
            Divider()
            Button(L("page.ask")) { MemoryWindow.show(project: proj?.root ?? folderRoot) }
            if let r = record, let n = nth { Button(L("day.page.nth", ["nth": n])) { SeriesWindow.show(record: r) } }
            if record != nil { Button(L("page.seriesPick")) { if ModuleGate.allow("series") { seriesPicking = true } } }
            Divider()
            barMenu
        } label: {
            Image(systemName: "ellipsis").font(.system(size: 15, weight: .semibold))
                .frame(width: DayHeroButtonStyle.height, height: DayHeroButtonStyle.height)
                .background(Color.white.opacity(0.17), in: RoundedRectangle(cornerRadius: t.radiusButton))
                .contentShape(Rectangle())
        }
        .menuStyle(.button).buttonStyle(.plain).menuIndicator(.hidden).fixedSize()
        .help(L("day.page.more")).accessibilityLabel(L("day.page.more"))
        .background {
            Color.clear.popover(isPresented: $reassigning, arrowEdge: .bottom) { ReassignPickerView(file: file, done: { reassigning = false }).popoverInk() }
        }
        .background {
            Color.clear.popover(isPresented: $seriesPicking, arrowEdge: .bottom) {
                if let r = record {
                    SeriesPickerView(anchor: SeriesAnchor(file: r.file, title: r.title, project: r.project), done: { seriesPicking = false }).popoverInk()
                }
            }
        }
    }

    /// What the notes do not show: the tabs of the page in the other styles, without the summary and the transcript.
    private func dayPlaces(_ o: CallOutcome) -> [(String, String)] {
        pageTabs(o).filter { !["summary", "transcript", "followup"].contains($0.0) } + [("details", L("day.page.details"))]
    }

    // MARK: left

    private var daySwitch: some View {
        HStack(spacing: 4) {
            ForEach([false, true], id: \.self) { talk in
                Button { dayTalk = talk } label: {
                    Text(L(talk ? "day.page.talk" : "day.page.summary")).font(t.homeText(14, .semibold))
                        .foregroundStyle(dayTalk == talk ? PN.C.text : PN.C.text2)
                        .frame(maxWidth: .infinity).frame(height: 36)
                        .background(dayTalk == talk ? PN.C.bg : .clear, in: RoundedRectangle(cornerRadius: t.radiusField - 2))
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain).accessibilityAddTraits(dayTalk == talk ? .isSelected : [])
            }
        }
        .padding(4).background(PN.C.surface2, in: RoundedRectangle(cornerRadius: t.radiusField))
    }

    private func dayLeft(_ o: CallOutcome, _ agenda: [(text: String, state: String)], _ proj: Project?, _ ws: Workspace?) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 20) {
                if tab != "summary", tab != "transcript" {
                    HStack(spacing: 4) {
                        Button { tab = "summary" } label: {
                            Image(systemName: "chevron.left").font(.system(size: 12, weight: .semibold)).foregroundStyle(PN.C.text2)
                                .frame(width: 24, height: 28, alignment: .leading).contentShape(Rectangle())
                        }
                        .buttonStyle(.plain).help(L("day.page.summary")).accessibilityLabel(L("day.page.summary"))
                        Text(dayPlace(o)).help(tab == "followup" ? L("followup.shortcut") : tab == "discussed" ? dayMadeBy : "").font(t.homeText(16, .semibold)).foregroundStyle(PN.C.text).accessibilityAddTraits(.isHeader)
                    }
                }
                dayNotices
                switch tab {
                case "decisions": decisionsSection(o, proj, ws)
                case "tasks": tasksTab(o, proj, ws)
                case "risks": risks(o, proj)
                case "followup": followUpTab(o)
                case "sales": salesSection(cardRoot(proj, ws))
                case "analysis":
                    CallAnalysisSectionView(file: file, runs: page.analysisRuns, rules: page.analysisRules, status: analysisStatus) { at in dayOpen(at) }
                case "discussed": dayDiscussed(o, agenda).padding(.horizontal, DayNotesEdge.air)
                case "details": statusLines(o)
                default: dayNotes(o).padding(.horizontal, DayNotesEdge.air)
                }
            }
            .padding(.bottom, 28).frame(maxWidth: .infinity, alignment: .leading)
        }
        .id(tab)                             // another place opens from its top, with its name and the way back
        .scrollIndicators(.never)            // the lines end where the head and the player end
        .mask(DayListEdge())
    }

    /// Said only when there is something to say: the server is down, the notes are older than the speakers, an action's answer.
    @ViewBuilder private var dayNotices: some View {
        if remoteDown { Text(L("storage.serverDown")).font(t.homeText(14)).foregroundStyle(PN.C.recText).fixedSize(horizontal: false, vertical: true) }
        meetQuestion
        ForEach([note, meetNote, makeNote].filter { !$0.isEmpty }, id: \.self) { s in
            Text(s).font(t.homeText(14)).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true)
        }
        if page.notesStale, !(CallEngine.shared.isRunning && CallEngine.shared.lastFile == file) { NotesStaleBar(file: file) }
    }

    @ViewBuilder private func dayNotes(_ o: CallOutcome) -> some View {
        let m = page.meeting ?? MeetingNotes.Notes(), lists = page.lists
        if exportOpen { ExportPanel(file: file, title: Self.title(file), outcome: o, commitments: items) { exportOpen = false } }
        if m.isEmpty {
            if page.loaded { dayNoNotes }
        } else if !m.tldr.isEmpty {
            Text(CallNotes.md(m.tldr)).font(t.homeText(15)).lineSpacing(3).foregroundStyle(PN.C.text)
                .textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
        }
        let steps = items.filter(\.mine) + items.filter { !$0.mine }
        let lc = leadCall, added = leadMember(lc)       // PB-330: a lead's tasks and comments on this call
        DayOwnItems(share: player.share, tasks: steps.isEmpty ? lists.tasks.map(\.text) : steps.map(\.text), decisions: lists.decisionItems.map(\.text), risks: lists.riskItems.map(\.text)) { own in
            if !steps.isEmpty {
                daySection(L("page.tab.nextSteps"), "tasks") { ForEach(Array(steps.enumerated()), id: \.element.id) { n, c in
                    dayStep(c, own("task", n))
                    if let lc { LeadCommentsView(call: lc.call, org: lc.org, taskID: leadTaskID(c)) }
                }
                if let added { added } }
            } else if !lists.tasks.isEmpty {
                daySection(L("page.tab.nextSteps"), "tasks") {
                    ForEach(Array(lists.tasks.enumerated()), id: \.offset) { n, k in
                        let who = k.mine == true ? L("day.you") : k.owner
                        dayRow(who.isEmpty ? k.text : L("day.step", ["who": who, "what": k.text]), k.t, hint: k.due, own: own("task", n))
                    }
                    if let added { added }
                }
            } else if let added {
                daySection(L("page.tab.nextSteps"), "tasks") { added }
            }
            dayItems(L("day.page.decided"), "decisions", lists.decisionItems) { own("decision", $0) }
            dayItems(L("day.page.open"), "discussed", m.open)
            dayItems(L("page.tab.risks"), "risks", lists.riskItems.map { i in
                var i = i; if i.t.isEmpty { i.t = lists.riskTimes[i.text] ?? "" }; return i
            }) { own("risk", $0) }
            if !m.isEmpty, lists.isEmpty, items.isEmpty, m.open.isEmpty, added == nil {
                Text(L("page.sum.nothingDecided")).font(t.homeText(14)).foregroundStyle(PN.C.text2)
            }
        }
        let more = dayPlaces(o).filter { !["decisions", "tasks", "risks"].contains($0.0) }
        ViewThatFits(in: .horizontal) {
            HStack(spacing: 18) { ForEach(more, id: \.0) { k, name in dayLink(k, name) } }
            VStack(alignment: .leading, spacing: 8) { ForEach(more, id: \.0) { k, name in dayLink(k, name) } }
        }
        .background { Color.clear.task(id: lc?.call ?? "") { await loadLead(lc) } }
    }

    private func dayLink(_ k: String, _ name: String) -> some View { HomeLink(name, size: 14, color: PN.C.text2) { tab = k } }

    private var dayNoNotes: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text(L("page.mn.noneTitle")).font(t.homeText(16, .semibold)).foregroundStyle(PN.C.text)
            HStack(spacing: 12) {
                Button(making ? L("page.mn.making") : L("page.mn.make")) { makeMeeting() }.buttonStyle(.pnPrimary).fixedSize().disabled(making)
                    .help(L(page.hasNotesFile ? "page.mn.cost" : "page.mn.costFull") + "\n" + L("day.page.write.help"))
                if making { PNSpinner(size: 18) }
            }
        }
    }

    /// The heading opens the full list, where a line is edited, added, sent to Notion or HubSpot.
    private func daySection<V: View>(_ title: String, _ place: String, @ViewBuilder _ rows: () -> V) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Button { tab = place } label: {
                HStack(spacing: 6) {
                    Text(title).font(t.homeText(15, .semibold)).foregroundStyle(PN.C.text)
                    Image(systemName: "chevron.right").font(.system(size: 10, weight: .semibold)).foregroundStyle(PN.C.text3)
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain).help(L("day.page.details.see")).padding(.bottom, 2).accessibilityAddTraits(.isHeader)
            rows()
        }
    }

    @ViewBuilder private func dayItems(_ title: String, _ place: String, _ list: [MeetingNotes.Item], own: @escaping (Int) -> DayOwnItem? = { _ in nil }) -> some View {
        if !list.isEmpty {
            daySection(title, place) {
                ForEach(Array(list.enumerated()), id: \.offset) { n, it in dayRow(it.text, it.t, hint: it.by, own: own(n)) }
            }
        }
    }

    private func dayRow(_ text: String, _ clock: String, hint: String = "", own: DayOwnItem? = nil) -> some View {
        DayOwnRow(share: player.share, own: own) { comment in
            DayNoteRow(text: text, clock: clock, hint: hint, comment: comment, player: player, open: dayOpen) { EmptyView() }
        }
    }

    private func dayStep(_ c: Commitment, _ own: DayOwnItem?) -> some View {
        let done = c.status == "done", late = !done && CommitmentRegister.isOverdue(c)
        let who = c.mine ? L("day.you") : c.owner.prefix(1).uppercased() + c.owner.dropFirst()
        return DayOwnRow(share: player.share, own: own) { comment in
            DayNoteRow(text: L("day.step", ["who": who, "what": c.text]), clock: c.t, hint: c.due.isEmpty ? "" : Register.dueText(c.due),
                       late: late ? Register.dueText(c.due) : "", done: done, comment: comment, player: player, open: dayOpen) {
                Toggle("", isOn: Binding(get: { done }, set: { on in     // PB-17: a linked item ticks its HubSpot task
                    if !HubSpotTasks.shared.mark(c, on ? "done" : "reopen") { register.mark(c, on ? "done" : "reopen") } }))
                    .toggleStyle(.pnCheckbox).labelsHidden().accessibilityLabel(L("reg.markDoneA11y", ["text": c.text]))
            }
        }
    }

    /// What was discussed: the topics, each opens in place; then what else the notes keep. The short summary, the decisions
    /// and the tasks are on the first screen and not said again.
    @ViewBuilder private func dayDiscussed(_ o: CallOutcome, _ agenda: [(text: String, state: String)]) -> some View {
        let m = page.meeting ?? MeetingNotes.Notes(), topics = Self.dayTopics(m, page.topics)
        VStack(alignment: .leading, spacing: 6) {
            ForEach(Array(topics.enumerated()), id: \.offset) { i, tp in dayTopic(i, tp) }
            // the story of the call and what the notes were not sure about, closed until asked for
            if !m.recap.isEmpty { dayTopic(-1, DayTopic(title: L("page.mn.recap"), points: m.recap + [m.recapNote].filter { !$0.isEmpty })) }
            if !m.unclear.isEmpty { dayTopic(-2, DayTopic(title: L("page.mn.unclear"), points: m.unclear.map(\.text))) }
            if topics.isEmpty, m.recap.isEmpty { Text(L("home.noNotes")).font(t.homeText(14)).foregroundStyle(PN.C.text2) }
        }
        dayTold(L("page.mn.threads"), m.threads)
        dayTold(L("page.mn.changed"), m.changed)
        dayTold(nextCallLabel, page.nextCall.map { MeetingNotes.Item(text: $0) })
        if !agenda.isEmpty { agendaSection(agenda) }
        lines("open", L("day.page.open"), o.openQuestions) { saveLists(o, open: $0, section: "open") }
    }

    @ViewBuilder private func dayTold(_ title: String, _ list: [MeetingNotes.Item]) -> some View {
        if !list.isEmpty {
            VStack(alignment: .leading, spacing: 6) {
                Text(title).font(t.homeText(15, .semibold)).foregroundStyle(PN.C.text).padding(.bottom, 2).accessibilityAddTraits(.isHeader)
                ForEach(Array(list.enumerated()), id: \.offset) { _, it in dayRow(it.text, it.t) }
            }
        }
    }

    private func dayTopic(_ i: Int, _ tp: DayTopic) -> some View {
        DayTopicRow(title: tp.title, told: tp.told, points: tp.points, quotes: tp.quotes, clock: tp.clock, shown: openQuotes.contains(i),
                    player: player, open: dayOpen) { if openQuotes.contains(i) { openQuotes.remove(i) } else { openQuotes.insert(i) } }
    }

    struct DayTopic { var title = "", told = "", points: [String] = [], quotes: [String] = [], clock = "" }

    /// One list out of the two that the notes keep: the topics with their outcome, and the same ones with the quotes. A topic
    /// that only one of them has is kept.
    private static func dayTopics(_ m: MeetingNotes.Notes, _ quoted: [CallNotes.Topic]) -> [DayTopic] {
        func bare(_ s: String) -> String { CallNotes.plain(s).lowercased().trimmingCharacters(in: .whitespacesAndNewlines) }
        var rest = quoted
        var out: [DayTopic] = m.topics.map { tp in
            var d = DayTopic(title: tp.title, told: tp.outcome.prefix(1).uppercased() + tp.outcome.dropFirst(), points: tp.points.map(\.text), clock: tp.t)
            if let k = rest.firstIndex(where: { bare($0.title) == bare(tp.title) }) {
                let q = rest.remove(at: k), said = Set(([d.told] + d.points).map(bare))
                d.points += q.body.filter { !said.contains(bare($0)) }
                d.quotes = q.quotes
                if d.clock.isEmpty { d.clock = q.time }
            }
            return d
        }
        out += rest.map { DayTopic(title: $0.title, points: $0.body, quotes: $0.quotes, clock: $0.time) }
        for i in out.indices where out[i].told.isEmpty && !out[i].points.isEmpty { out[i].told = out[i].points.removeFirst() }
        return out
    }

    private var dayMadeBy: String {
        guard let via = page.meeting?.madeVia, !via.isEmpty else { return "" }
        return L("page.mn.madeBy", ["route": AIRoute.name(via)])
    }

    // MARK: right

    @ViewBuilder private var dayRight: some View {
        if page.loaded && !page.transcriptOnDisk {
            Text(remoteDown ? L("storage.serverDown") : remoteBusy ? L("transcript.fromServer") : L("transcript.empty"))
                .font(t.homeText(15)).foregroundStyle(PN.C.text2).padding(13).frame(maxWidth: .infinity, alignment: .topLeading)
        } else {
            TranscriptView(file: file, at: nil, reloadToken: remoteLanded, day: player)
        }
    }
}

// MARK: what the team says about it

/// Finds the call on the server and reads what is said there, apart from the page: the notes, the conversation and the
/// player do not wait for it and are not read again. It asks once more when the call was synced meanwhile (its items are
/// on the server now), and not at all while the organization has no call_sharing or the call is not on the server.
private struct DayOwnReader: View {
    let file: String
    let share: DayCallShare
    @ObservedObject private var acct = PacenoteAccount.shared
    @ObservedObject private var sync = CallSyncService.shared
    private struct Ask: Equatable { let place: CallSharing.Place?; let synced: Date? }

    var body: some View {
        let s = sync.cachedState(for: file), p = CallSharing.place(s, me: acct.me?.userID ?? "") { DayTeamStore.shares($0) }
        Color.clear.task(id: Ask(place: p, synced: p == nil ? nil : s?.syncedAt)) { await share.startOwn(p) }
    }
}

/// The server's item behind a row of the notes.
struct DayOwnItem { let kind: String, id: String, threads: [CallSharing.Thread] }

/// The lists of the notes, each row with its item on the server, and under them what is said about the call.
private struct DayOwnItems<Lists: View>: View {
    @ObservedObject var share: DayCallShare
    let tasks: [String], decisions: [String], risks: [String]
    @ViewBuilder let lists: (@escaping (String, Int) -> DayOwnItem?) -> Lists

    var body: some View {
        let d = share.comments == nil ? nil : share.own, has = share.info.items
        let ids: [String: [String?]] = d.map { d in
            ["task": CallSharing.matched(tasks, d.tasks, items: has), "decision": CallSharing.matched(decisions, d.decisions, items: has), "risk": CallSharing.matched(risks, d.risks, items: has)]
        } ?? [:]
        let placed = CallSharing.placed(CallSharing.threads(d == nil ? [] : share.comments ?? []), items: Set(ids.values.joined().compactMap { $0 }))
        lists { kind, n in
            guard let l = ids[kind], l.indices.contains(n), let id = l[n] else { return nil }
            return DayOwnItem(kind: kind, id: id, threads: placed.at[id] ?? [])
        }
        if let d {
            DayCallComments(share: share, threads: placed.rest, names: Dictionary((d.tasks + d.decisions + d.risks).map { ($0.id, $0.text) }, uniquingKeysWith: { a, _ in a }))
        }
    }
}

/// A row with its comments under it. Without an item on the server it is the row alone.
private struct DayOwnRow<Row: View>: View {
    @ObservedObject var share: DayCallShare
    let own: DayOwnItem?
    @ViewBuilder let row: ((() -> Void)?) -> Row
    @State private var writing = false

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            row(own != nil && share.canComment ? { writing = true } : nil)
            if let o = own { DayItemThreads(share: share, kind: o.kind, id: o.id, threads: o.threads, writing: $writing) }
        }
    }
}

/// One of the two sides of the page; in a narrow window the other one waits behind it.
private struct DaySide: ViewModifier {
    let shown: Bool
    func body(content: Content) -> some View {
        content.opacity(shown ? 1 : 0).allowsHitTesting(shown).disabled(!shown).accessibilityHidden(!shown)
    }
}

/// A list ends softly over the player: no row is cut through its words.
private struct DayListEdge: View {
    var body: some View {
        VStack(spacing: 0) {
            Rectangle()
            LinearGradient(colors: [.black, .clear], startPoint: .top, endPoint: .bottom).frame(height: 24)
        }
    }
}

/// What was said on one topic: a click opens its points and the words of the people in place.
struct DayTopicRow: View {
    let title: String
    var told = ""
    var points: [String] = []
    var quotes: [String] = []
    var clock = ""
    var hint = ""
    let shown: Bool
    @ObservedObject var player: DayCallPlayer
    let open: (String) -> Void
    let toggle: () -> Void
    @State private var hover = false
    @Environment(\.pnTheme) private var t

    var body: some View {
        let more = !points.isEmpty || !quotes.isEmpty, at = player.label(clock)
        VStack(alignment: .leading, spacing: 4) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Button { if more { toggle() } } label: {
                    HStack(alignment: .firstTextBaseline, spacing: 6) {
                        Text(CallNotes.md(title)).font(t.homeText(15, .semibold)).foregroundStyle(PN.C.text).multilineTextAlignment(.leading)
                            .fixedSize(horizontal: false, vertical: true)
                        if more {
                            Image(systemName: "chevron.right").font(.system(size: 10, weight: .semibold)).foregroundStyle(PN.C.text2)
                                .rotationEffect(.degrees(shown ? 90 : 0))
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading).contentShape(Rectangle())
                }
                .buttonStyle(.plain).disabled(!more).accessibilityAddTraits(shown ? .isSelected : [])
                if !at.isEmpty {
                    Button { open(clock) } label: {
                        DayMoment(text: at, plays: player.plays)
                    }
                    .buttonStyle(.plain).help(L(player.plays ? "day.page.jump" : "day.page.jumpText")).accessibilityLabel(L("day.page.jumpText") + ", " + at)
                }
            }
            if !told.isEmpty { line(told, PN.C.text2) }
            if shown {
                VStack(alignment: .leading, spacing: 8) {
                    ForEach(Array(points.enumerated()), id: \.offset) { _, p in line(p, PN.C.text) }
                    ForEach(Array(quotes.enumerated()), id: \.offset) { _, q in line(q, PN.C.text2).padding(.leading, 14) }
                }
                .padding(.top, 6)
            }
        }
        .padding(.horizontal, 14).padding(.vertical, 10)
        .background(hover && more ? PN.C.rule : PN.C.surface2, in: RoundedRectangle(cornerRadius: t.radiusField))
        .onHover { hover = $0 }
        .help(hint)
    }

    private func line(_ s: String, _ ink: Color) -> some View {
        Text(CallNotes.md(s)).font(t.homeText(14)).lineSpacing(2).foregroundStyle(ink).textSelection(.enabled)
            .fixedSize(horizontal: false, vertical: true).frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// The coloured head of a recorded call: when, who, the name and the buttons.
struct DayCallHead<Actions: View>: View {
    let fill: Color
    let when: String
    let title: String
    var hint = ""
    var people: [String] = []
    /// What is wrong with the call (its notes, its copy), behind a sign; "" when nothing is.
    var warning = ""
    var openWarning: () -> Void = {}
    @ViewBuilder let actions: () -> Actions
    @Environment(\.pnTheme) private var t

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 10) {
                Text(when).font(t.homeText(15, .semibold)).lineLimit(1)
                if !warning.isEmpty {
                    Button(action: openWarning) { Image(systemName: "exclamationmark.triangle.fill").font(.system(size: 13)) }
                        .buttonStyle(.plain).help(warning).accessibilityLabel(warning)
                }
                Spacer(minLength: 0)
                DayPeople(names: people, ground: fill)
            }
            .frame(minHeight: 32)
            Text(title).font(t.homeDisplay(28, .bold)).tracking(-0.5).lineLimit(2).textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true).padding(.top, 4).help(hint).accessibilityAddTraits(.isHeader)
            DayButtons(content: actions).padding(.top, 14)
        }
        .foregroundStyle(.white)
        .padding(.horizontal, 24).padding(.top, 14).padding(.bottom, 18)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(fill, in: RoundedRectangle(cornerRadius: t.radiusCard - 4))
    }
}

/// The air a plate under the pointer has around a plain row.
enum DayNotesEdge { static let air: CGFloat = 10 }

/// A moment of the recording. The sign says that it is a place to listen to (or to read), not an hour of the day.
struct DayMoment: View {
    let text: String
    let plays: Bool
    @Environment(\.pnTheme) private var t
    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 4) {
            Image(systemName: plays ? "play.fill" : "text.alignleft").font(.system(size: 8)).accessibilityHidden(true)
            Text(text).font(t.homeText(13)).monospacedDigit()
        }
        .foregroundStyle(PN.C.text2).lineLimit(1).fixedSize().contentShape(Rectangle())
    }
}

/// A line of the notes: a click shows its words in the conversation and plays from there.
struct DayNoteRow<Lead: View>: View {
    let text: String
    let clock: String
    var hint = ""
    var late = ""
    var done = false
    /// Writes a comment on it; nil where there are none.
    var comment: (() -> Void)? = nil
    @ObservedObject var player: DayCallPlayer
    let open: (String) -> Void
    @ViewBuilder let lead: () -> Lead
    @State private var hover = false
    @Environment(\.pnTheme) private var t

    var body: some View {
        let at = player.label(clock)
        let on = !at.isEmpty && player.line != nil && player.lineOf(clock) == player.line
        let ground: Color = on ? PN.C.accent.opacity(0.16) : hover && !at.isEmpty ? PN.C.surface2 : .clear
        let go: String = at.isEmpty ? "" : L(player.plays ? "day.page.jump" : "day.page.jumpText")
        return HStack(alignment: .firstTextBaseline, spacing: 10) {
            lead()
            Text(CallNotes.md(text)).font(t.homeText(15)).foregroundStyle(done ? PN.C.text2 : PN.C.text).strikethrough(done)
                .textSelection(.enabled).fixedSize(horizontal: false, vertical: true).frame(maxWidth: .infinity, alignment: .leading)
            if !late.isEmpty { Text(late).font(t.homeText(13)).foregroundStyle(PN.C.notreadyText).lineLimit(1).fixedSize() }
            if !at.isEmpty {
                Button { open(clock) } label: {
                    DayMoment(text: at, plays: player.plays)
                }
                .buttonStyle(.plain).accessibilityLabel(L("day.page.jumpText") + ", " + at)
            }
            if let comment {
                // the sign stands over an empty text of the row, so the row is as high as without it
                Text(" ").font(t.homeText(14)).frame(width: 24).accessibilityHidden(true).overlay {
                    Button(action: comment) { Image(systemName: "text.bubble").font(.system(size: 13)).foregroundStyle(PN.C.text2).frame(width: 24, height: 24).contentShape(Rectangle()) }
                        .buttonStyle(.plain).help(L("day.team.c.write")).accessibilityLabel(L("day.team.c.write")).opacity(hover ? 1 : 0.6)
                }
            }
        }
        .padding(.vertical, 7)
        .background(RoundedRectangle(cornerRadius: t.radiusField).fill(ground).padding(.horizontal, -DayNotesEdge.air))      // plain rows on the edge of their heading
        .contentShape(Rectangle())
        .onTapGesture { if !at.isEmpty { open(clock) } }
        .onHover { hover = $0 }
        .help([hint, go].filter { !$0.isEmpty }.joined(separator: "\n"))
    }
}

/// The recording under the page.
struct DayPlayerBar: View {
    @ObservedObject var player: DayCallPlayer
    @ObservedObject var clock: DayPlayClock
    @State private var drag: Double?
    @Environment(\.pnTheme) private var t

    var body: some View {
        let total = max(1, player.axis.length)
        HStack(spacing: 12) {
            Button { player.toggle() } label: {
                Image(systemName: player.playing ? "pause.fill" : "play.fill").font(.system(size: 14)).foregroundStyle(PN.C.bg)
                    .frame(width: 36, height: 36).background(PN.C.accent, in: Circle()).contentShape(Circle())
            }
            .buttonStyle(.plain).disabled(player.hold.on).opacity(player.hold.on ? 0.45 : 1)
            .help(L(player.hold.on ? "day.page.held" : player.playing ? "day.page.pause" : "day.page.play"))
            .accessibilityLabel(L(player.playing ? "day.page.pause" : "day.page.play"))
            time(drag ?? clock.at)
            Slider(value: Binding(get: { min(total, drag ?? clock.at) }, set: { drag = $0 }), in: 0...total) { editing in
                if !editing, let d = drag { player.moved(to: d); drag = nil }
            }
            .controlSize(.small).tint(PN.C.accent).labelsHidden().accessibilityLabel(L("day.page.place"))
            time(player.axis.length)
            if player.video, let v = player.videoPath {
                Button { player.pause(); RecordingPlayerWindow.show(path: v) } label: {
                    Image(systemName: "rectangle.on.rectangle").font(.system(size: 14)).foregroundStyle(PN.C.text)
                        .frame(width: 36, height: 36).contentShape(Rectangle())
                }
                .buttonStyle(.plain).disabled(player.hold.on).opacity(player.hold.on ? 0.45 : 1)
                .help(L(player.hold.on ? "day.page.held" : "day.page.video")).accessibilityLabel(L("day.page.video"))
            }
            Menu {
                ForEach([Float(0.75), 1, 1.25, 1.5, 2], id: \.self) { r in
                    Toggle(Self.speed(r), isOn: Binding(get: { player.rate == r }, set: { _ in player.setRate(r) }))
                }
            } label: {
                Text(Self.speed(player.rate)).font(t.homeText(14, .semibold)).foregroundStyle(PN.C.text)
                    .frame(minWidth: 36, minHeight: 36).contentShape(Rectangle())
            }
            .menuStyle(.button).buttonStyle(.plain).menuIndicator(.hidden).fixedSize().help(L("day.page.speed")).accessibilityLabel(L("day.page.speed"))
        }
        .padding(.horizontal, 14).padding(.vertical, 8)
        .background(PN.C.surface2, in: RoundedRectangle(cornerRadius: t.radiusField))
    }

    private func time(_ x: Double) -> some View {
        Text(CallAxis.text(x)).font(t.homeText(13)).monospacedDigit().foregroundStyle(PN.C.text2).lineLimit(1).fixedSize()
    }

    static func speed(_ r: Float) -> String { String(format: "%gx", r) }
}

// MARK: the conversation

extension TranscriptView {
    /// The conversation next to the notes: find, one person only, the lines. A click on a line plays from it.
    func dayTalk(_ day: DayCallPlayer) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 8) {
                DaySearch(text: $q, hint: L("day.page.find")).help(L("page.transcript.local"))
                if busy { PNSpinner(size: 16) }
                let quiet = canEdit && !sp.voices        // the call keeps no voices: said by a dot and in the menu
                if speakers.count > 1 || quiet {
                    Menu {
                        if quiet { Text(L("transcript.spk.noVoicesShort")); Divider() }
                        Toggle(L("transcript.everyone"), isOn: Binding(get: { who == nil }, set: { _ in who = nil }))
                        ForEach(speakers, id: \.self) { k in Toggle(name(k), isOn: Binding(get: { who == k }, set: { who = $0 ? k : nil })) }
                    } label: {
                        Image(systemName: "person.2").font(.system(size: 14, weight: .medium)).foregroundStyle(who == nil ? PN.C.text2 : PN.C.accent)
                            .frame(width: 44, height: 44).background(PN.C.surface2, in: RoundedRectangle(cornerRadius: t.radiusField))
                            .overlay(alignment: .topTrailing) {
                                if quiet { Circle().fill(PN.C.notreadyText).frame(width: 7, height: 7).padding(9).accessibilityHidden(true) }
                            }
                            .contentShape(Rectangle())
                    }
                    .menuStyle(.button).buttonStyle(.plain).menuIndicator(.hidden).fixedSize()
                    .help([who.map { name($0) } ?? L("day.page.people"), quiet ? L("transcript.spk.noVoices") : ""].filter { !$0.isEmpty }.joined(separator: "\n"))
                    .accessibilityLabel(L("day.page.people")).accessibilityHint(quiet ? L("transcript.spk.noVoices") : "")
                }
            }
            notes.padding(.top, 8)
            if lines.isEmpty {
                if loadedOnce { emptyState } else { PNSpinner(size: 18).padding(13) }
                Spacer(minLength: 0)
            } else {
                dayLines(day)
            }
        }
        .onAppear { day.setLines(lines.map(\.t)) }
        .onChange(of: lines) { day.setLines(lines.map(\.t)) }
    }

    private func dayLines(_ day: DayCallPlayer) -> some View {
        let shown = turns
        return ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 0) {
                    if shown.isEmpty { Text(L("day.page.noOne")).font(t.homeText(14)).foregroundStyle(PN.C.text2).padding(13) }
                    ForEach(shown, id: \.first!.id) { turn in
                        ForEach(turn) { l in
                            DayTalkLine(line: l, first: l.id == turn[0].id, day: day, menu: { lineMenu(l) }) { dayName(l) }
                                .id(l.id)
                                .onAppear { day.visible.insert(l.id) }.onDisappear { day.visible.remove(l.id) }
                        }
                    }
                }
                .padding(.top, 8).padding(.bottom, 28)
            }
            .mask(DayListEdge())
            .onChange(of: day.jump) { _, j in
                guard let j else { return }
                // a line hidden by the search or by the choice of a person is shown again
                if !shown.contains(where: { $0.contains { $0.id == j.line } }) { q = ""; who = nil }
                DispatchQueue.main.async { withAnimation(.easeOut(duration: 0.2)) { proxy.scrollTo(j.line, anchor: .center) } }
            }
            .onAppear { if let j = day.jump { DispatchQueue.main.async { proxy.scrollTo(j.line, anchor: .center) } } }
        }
    }

    @ViewBuilder private func dayName(_ l: CallSpeakers.Line) -> some View {
        let label = Text(sp.isMe(l) ? L("day.you") : sp.display(l)).font(t.homeText(14, .semibold)).foregroundStyle(PN.C.text).lineLimit(1)
        if canEdit, let s = sp.owner(l) {
            Menu { speakerMenu(s) } label: { label.contentShape(Rectangle()) }
                .menuStyle(.button).buttonStyle(.plain).menuIndicator(.hidden).fixedSize().help(L("transcript.spk.menuHelp"))
        } else { label }
    }
}

/// One line of the conversation; the first of a turn has the name and the time over it.
struct DayTalkLine<Name: View, M: View>: View {
    let line: CallSpeakers.Line
    let first: Bool
    @ObservedObject var day: DayCallPlayer
    @ViewBuilder let menu: () -> M
    @ViewBuilder let name: () -> Name
    @State private var hover = false
    @Environment(\.pnTheme) private var t

    var body: some View {
        let on = day.line == line.id
        let ground: Color = on ? PN.C.accent.opacity(0.16) : hover ? PN.C.surface2 : .clear
        return VStack(alignment: .leading, spacing: 2) {
            if first {
                HStack(alignment: .firstTextBaseline, spacing: 9) {
                    name()
                    Button { day.go(to: line.id) } label: {
                        Text(day.label(line.t)).font(t.homeText(13)).monospacedDigit().foregroundStyle(PN.C.text2).contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                }
            }
            Text(line.text).font(t.homeText(15)).lineSpacing(2).foregroundStyle(PN.C.text).textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true).frame(maxWidth: .infinity, alignment: .leading)
        }
        .padding(.horizontal, 13).padding(.top, first ? 8 : 3).padding(.bottom, on ? 8 : 3)
        .background(ground, in: RoundedRectangle(cornerRadius: t.radiusField))
        .contentShape(Rectangle())
        .onTapGesture { day.go(to: line.id) }
        .onHover { hover = $0 }
        .contextMenu { menu() }
        .help(day.plays ? L("day.page.jump") : "")
    }
}
