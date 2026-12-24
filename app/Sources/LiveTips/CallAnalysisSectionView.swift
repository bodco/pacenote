import AppKit
import SwiftUI
import LiveTipsCore

/// The rules file of call analysis, read once, off the main thread (the first page that needs it reads it there).
let callAnalysisRules = CallAnalysisPresets.parse(CallAnalysisService.rulesText())

func L(_ t: CallAnalysisSection.Text) -> String { L(t.key, t.args) }

/// PB-15 A8 (spec docs/specs/PB-15-call-analysis-presets.md, 10.1, 7.1, 7.3): the Analysis tab of the call page. The
/// person's own analysis, always in full: the standard, its source and the percent (or the state); one row per
/// criterion with its level mark and a one-line explanation, a click opens the quotes (their times jump to the
/// transcript) and the "You could say" phrase with a copy button; a raised hard flag as a note for the person only;
/// what went well and what to say differently next time; who else sees it. What is shown comes from LiveTipsCore
/// CallAnalysisSection (CoreChecks callAnalysisSectionPB15); this view only draws it.
/// A9 (5.2, 7.3, 5.4; CoreChecks callAnalysisAgainPB15): the latest run is shown, a switcher picks an earlier one;
/// "Analyse again with..." lists the person's team presets first and labels the rest "For me only"; "Delete analysis"
/// removes every run of the call from this Mac after a confirmation; the first-run note shows once.
struct CallAnalysisSectionView: View {
    let file: String
    let runs: [CallAnalysisRuns.Stored]
    let rules: CallAnalysisPresets.File
    let status: CallAnalysisSection.Text?
    /// A quote's time: the transcript at that line.
    let jump: (String) -> Void
    @ObservedObject private var sm = SalesMethods.shared
    @ObservedObject private var service = CallAnalysisService.shared
    @ObservedObject private var cfg = AppConfigStore.shared
    @ObservedObject private var sync = CallSyncService.shared
    @ObservedObject private var acct = PacenoteAccount.shared
    @ObservedObject private var notice = CallAnalysisNoticeStore.shared
    @State private var open = Set<String>()
    @State private var copied = ""
    /// The run picked in the switcher (nil: the latest).
    @State private var picked: String?
    @State private var confirmDelete = false
    /// The call whose page showed the first-run note: it stays there for this page view, then never again.
    @State private var firstRunShownFor: String?
    @Environment(\.pnTheme) private var t

    /// A run of this call is queued or in progress, or the call is still on: the menu and delete wait.
    private var busy: Bool { service.busy(file) || (CallEngine.shared.isRunning && CallEngine.shared.lastFile == file) }

    private var firstRunNote: CallAnalysisSection.Text? {
        if firstRunShownFor == file { return CallAnalysisSection.Text("analysis.first_run") }
        if SheetShots.active || ShotDemo.active { return nil }      // offscreen pictures: a fixed page, no config write
        let c = cfg.config
        let auto = CallAnalysisJob.autoOn(setting: c.analysisAuto, me: PacenoteAccount.shared.analysisMe)
        return CallAnalysisSection.firstRun(seen: c.analysisFirstRunSeen, autoOn: auto, hasRuns: !runs.isEmpty)
    }

    /// A16 (7.3): who else sees the shown run, from the same inputs the sync uses (CallSyncService.run): the call's
    /// organization by the order of its sync (offline, the last `/v1/me`), no block in a personal space, the call's private
    /// mark, the project's AI permission, the call's start and the person's notice confirmation.
    private func seesLine(_ run: CallAnalysisRuns.Stored) -> CallAnalysisSection.Text {
        if SheetShots.active || ShotDemo.active { return CallAnalysisSection.Text("analysis.sees_none") }   // a fixed page
        let st = sync.cachedState(for: file) ?? CallSync.State()
        let project = sync.project(for: file)
        let org = CallAnalysisTeamType.callOrg(project: project, me: acct.analysisMe, stored: st.orgID, onServer: !st.callID.isEmpty).org
        let block = (org?.isPersonal ?? true) ? nil : org?.analysis
        let start = CallHistory.shared.records.first { $0.file == file }?.start ?? CallHistory.startFromName(file)
        let confirmed = notice.isConfirmed(userID: acct.session?.userID ?? "", orgID: org?.id ?? "", since: block?.evidenceSince)
        return CallAnalysisSection.sees(shown: run, runs: runs, synced: project != nil && CallSync.sends(st), block: block, isPrivate: st.isPrivate,
                                        apiAllowed: project?.apiAllowed ?? false, start: start, noticeConfirmed: confirmed, rules: rules)
    }

    /// PB-336: the limit this call misses for an automatic run, with its measured value (nil: it passes, it has a run,
    /// or it is not read yet); an own-lines miss offers "Analyze anyway".
    @State private var short: CallAnalysisJob.Transcript.Short?

    private var callOn: Bool { CallEngine.shared.isRunning && CallEngine.shared.lastFile == file }

    /// The page's state line with the missed limit and its measured value; nothing new while the call is on.
    private var shownStatus: CallAnalysisSection.Text? {
        callOn ? status : CallAnalysisSection.withLimit(status, short: short, hasRuns: !runs.isEmpty)
    }

    /// Reads the transcript and its speakers.json off the main thread, counted as the job counts it.
    private func loadShort() async {
        if SheetShots.active || ShotDemo.active || !runs.isEmpty { short = nil; return }     // offscreen pictures: a fixed page
        let f = file, me = PyTool.meLabel
        let (s, facts) = await Task.detached(priority: .utility) { () -> (CallAnalysisJob.Transcript.Short?, String) in
            guard let tr = CallAnalysisJob.Transcript.load(path: f, me: me), !tr.lines.isEmpty else { return (nil, "") }
            return (tr.shortReason(manual: false), tr.logFacts)
        }.value
        short = s
        // the measured values and the limits in the app log when the page says why there is no run
        if s != nil { AppLog.app("call analysis: limits \(facts) call=\(AppLog.stem(f))") }
    }

    /// Reads again when this call's job starts or ends (a page open during the call read it short of minutes).
    private var shortKey: String {
        "\(file)|\(runs.count)|\(service.runningFile == file)|\(service.last[file]?.code ?? "")|\(callOn)"
    }

    /// The Sales method's criterion names by their run key ("method.<method>.<key>").
    private var methodNames: [String: String] {
        var m: [String: String] = [:]
        for meth in sm.methods { for c in meth.criteria where !c.name.isEmpty { m["method.\(meth.key).\(c.key)"] = c.name } }
        return m
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if let s = shownStatus {
                Text(L(s)).font(t.homeText(14)).foregroundStyle(PN.C.text2)
                    .fixedSize(horizontal: false, vertical: true).padding(.bottom, 16)
            }
            if !callOn && CallAnalysisSection.canRunAnyway(short, hasRuns: !runs.isEmpty) {
                Button(L("analysis.run_anyway")) { service.again(file: file, preset: service.resolution(file).resolved.preset) }
                    .disabled(busy || rules.presets.isEmpty).padding(.bottom, 16)
            }
            if let note = firstRunNote {
                Text(L(note)).font(t.homeText(14)).foregroundStyle(PN.C.text2)
                    .fixedSize(horizontal: false, vertical: true).pageTint().padding(.bottom, 16)
                    .onAppear { markFirstRunSeen() }
            }
            controls
            if let run = CallAnalysisSection.selected(runs, id: picked) {
                let v = CallAnalysisSection.shown(run, rules: rules, lang: L10n.lang, methodNames: methodNames)
                header(v)
                ForEach(v.rows, id: \.key) { r in row(r) }
                ForEach(v.flags, id: \.key) { r in flag(r) }
                highlights(L("analysis.went_well"), v.wentWell, phrase: false)
                highlights(L("analysis.next_time"), v.nextTime, phrase: true)
                Text(L(seesLine(run)))
                    .font(t.homeText(13)).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true).padding(.top, 20)
            }
        }
        .frame(maxWidth: 760, alignment: .leading)
        .onAppear { if runs.contains(where: { $0.preset == "sales" }) { sm.load() } }
        .task(id: shortKey) { await loadShort() }       // PB-336: a new call, a run added or deleted, the job or the call
        .onChange(of: runs.first?.id) { _, _ in       // a new run or a delete: the latest; a Sales rerun needs the method's names
            picked = nil; open = []
            if runs.first?.preset == "sales" { sm.load() }
        }
        .onChange(of: picked) { _, _ in open = [] }
        .confirmationDialog(L("analysis.delete.confirm"), isPresented: $confirmDelete) {
            Button(L("analysis.delete"), role: .destructive) { service.delete(file: file) }
            Button(L("common.cancel"), role: .cancel) {}
        }
    }

    /// The run switcher (two runs or more), "Analyse again with..." and "Delete analysis", in one line.
    @ViewBuilder private var controls: some View {
        let sw = CallAnalysisSection.switcher(runs)
        let shownID = CallAnalysisSection.selected(runs, id: picked)?.id
        let res = service.resolution(file)
        HStack(spacing: 14) {
            if !sw.isEmpty {
                AppMenu(name: L("analysis.runs"), arrow: true) {
                    ForEach(sw, id: \.id) { i in
                        let line = L(i.label(name: rules.preset(i.preset) == nil ? i.preset : L(i.nameKey), time: Self.time(i.at)))
                        AppMenuTick(line, on: i.id == shownID) { picked = i.latest ? nil : i.id } old: {
                            if i.id == shownID { Label(line, systemImage: "checkmark") } else { Text(line) }
                        }
                    }
                } label: { Text(L("analysis.runs")) }
                .menuStyle(.borderlessButton).fixedSize()
            }
            AppMenu(name: L(CallAnalysisSection.menuTitle(hasRuns: !runs.isEmpty)), arrow: true) {
                ForEach(CallAnalysisSection.menu(resolved: res.resolved, teamPresets: res.teamPresets, rules: rules), id: \.preset) { m in
                    let line = m.note.map { L(m.nameKey) + ", " + L($0) } ?? L(m.nameKey)
                    AppMenuTick(line, on: m.current) { service.again(file: file, preset: m.preset) } old: {
                        if m.current { Label(line, systemImage: "checkmark") } else { Text(line) }
                    }
                }
            } label: { Text(L(CallAnalysisSection.menuTitle(hasRuns: !runs.isEmpty))) }
            .menuStyle(.borderlessButton).fixedSize()
            .disabled(busy || rules.presets.isEmpty)
            Spacer(minLength: 8)
            if !runs.isEmpty {
                Button(L("analysis.delete")) { confirmDelete = true }
                    .buttonStyle(.link).font(t.homeText(13)).disabled(busy)
            }
        }
        .font(t.homeText(13))
        .padding(.bottom, 16)
    }

    private static func time(_ d: Date) -> String {
        let f = DateFormatter()
        f.dateStyle = .medium; f.timeStyle = .short
        f.locale = Locale(identifier: L10n.lang == "uk" ? "uk_UA" : "en_US")
        return f.string(from: d)
    }

    /// Shown once: the flag is saved the first time the note appears; the note stays for this page view.
    private func markFirstRunSeen() {
        guard firstRunShownFor == nil, !SheetShots.active, !ShotDemo.active else { return }
        firstRunShownFor = file
        BackgroundIO.saveQueue.async {
            var c = AppConfig.load(from: AppPaths.config)
            guard !c.analysisFirstRunSeen else { return }
            c.analysisFirstRunSeen = true
            try? c.save(to: AppPaths.config)
        }
    }

    /// The standard's name with the percent on the right; under it the source and, without a percent, the state.
    @ViewBuilder private func header(_ v: CallAnalysisSection.Shown) -> some View {
        let name = v.presetNameKey.map { L($0) } ?? v.preset
        PageSectionHead(title: L("analysis.preset", ["preset": name])) {
            if v.score != nil, let h = v.headline {
                Text(L(h)).font(t.homeMono(13, .semibold)).monospacedDigit().foregroundStyle(PN.C.text)
            }
        }
        VStack(alignment: .leading, spacing: 4) {
            if let s = v.source { Text(L(s)).font(t.homeText(13)).foregroundStyle(PN.C.text3) }
            if v.score == nil, let h = v.headline { Text(L(h)).font(t.homeText(15)).foregroundStyle(PN.C.text2) }
            if !v.summary.isEmpty { Text(v.summary).font(t.homeText(15)).foregroundStyle(PN.C.text) }
        }
        .fixedSize(horizontal: false, vertical: true)
        .padding(.bottom, 12)
    }

    /// One criterion: the mark, the name, the explanation on one line; a click opens the quotes and the phrase.
    @ViewBuilder private func row(_ r: CallAnalysisSection.Row) -> some View {
        let isOpen = open.contains(r.key)
        let more = !r.evidence.isEmpty || !r.better.isEmpty || !r.explanation.isEmpty
        VStack(alignment: .leading, spacing: 8) {
            Button {
                if isOpen { open.remove(r.key) } else { open.insert(r.key) }
            } label: {
                HStack(alignment: .firstTextBaseline, spacing: 10) {
                    AnalysisLevelMark(glyph: r.glyph)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(r.name).font(t.homeText(15, .semibold)).foregroundStyle(PN.C.text)
                        if !r.explanation.isEmpty && !isOpen {
                            Text(r.explanation).font(t.homeText(13)).foregroundStyle(PN.C.text2).lineLimit(1)
                        }
                    }
                    Spacer(minLength: 8)
                    if more {
                        Image(systemName: isOpen ? "chevron.up" : "chevron.down").font(.system(size: 10, weight: .semibold)).foregroundStyle(PN.C.text3)
                    }
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .disabled(!more)
            .accessibilityElement(children: .combine)
            .accessibilityValue(L(r.glyph.labelKey))
            if isOpen { detail(r).padding(.leading, 24) }
        }
        .pageRow()
    }

    @ViewBuilder private func detail(_ r: CallAnalysisSection.Row) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            if !r.explanation.isEmpty {
                Text(r.explanation).font(t.homeText(14)).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true)
            }
            ForEach(Array(r.evidence.enumerated()), id: \.offset) { _, q in
                VStack(alignment: .leading, spacing: 2) {
                    Text("\u{201C}" + q.quote + "\u{201D}").font(t.homeText(14)).foregroundStyle(PN.C.text).fixedSize(horizontal: false, vertical: true)
                    if !q.t.isEmpty {
                        Button { jump(q.t) } label: {
                            Text(L(q.label)).font(t.homeMono(12, .semibold)).foregroundStyle(PN.C.accent)
                        }
                        .buttonStyle(.plain).help(L("page.mn.jump"))
                    }
                }
            }
            if !r.better.isEmpty { phrase(r) }
        }
    }

    /// "You could say" and the phrase, with a copy button.
    private func phrase(_ r: CallAnalysisSection.Row) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(t.cased(L("analysis.better"))).font(t.homeMono(11, .semibold)).foregroundStyle(PN.C.text3)
            HStack(alignment: .firstTextBaseline, spacing: 10) {
                Text(r.better).font(t.homeText(15)).foregroundStyle(PN.C.text).fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 8)
                Button(copied == r.key ? "\u{2713}" : L("analysis.copy")) {
                    NSPasteboard.general.clearContents()
                    NSPasteboard.general.setString(r.better, forType: .string)
                    copied = r.key
                }
                .buttonStyle(.link).font(t.homeText(13))
            }
        }
    }

    /// A hard flag raised in the call (section 8): what happened, for the person only.
    private func flag(_ r: CallAnalysisSection.Row) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(r.name).font(t.homeText(15, .semibold)).foregroundStyle(PN.C.text)
            if !r.explanation.isEmpty { Text(r.explanation).font(t.homeText(14)).foregroundStyle(PN.C.text2) }
            ForEach(Array(r.evidence.enumerated()), id: \.offset) { _, q in
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Text("\u{201C}" + q.quote + "\u{201D}").font(t.homeText(14)).foregroundStyle(PN.C.text)
                    if !q.t.isEmpty { PageTimeLink(time: q.t) { jump(q.t) } }
                }
            }
            Text(L("analysis.flag")).font(t.homeText(13)).foregroundStyle(PN.C.text3)
        }
        .fixedSize(horizontal: false, vertical: true)
        .pageTint()
        .padding(.top, 16)
    }

    /// What went well (the criterion and why) and what to say differently (the criterion and its phrase), two lines each.
    @ViewBuilder private func highlights(_ title: String, _ rows: [CallAnalysisSection.Row], phrase: Bool) -> some View {
        if !rows.isEmpty {
            VStack(alignment: .leading, spacing: 0) {
                PageSectionHead(title: title)
                ForEach(rows, id: \.key) { r in
                    let line = phrase && !r.better.isEmpty ? r.better : r.explanation
                    VStack(alignment: .leading, spacing: 2) {
                        Text(r.name).font(t.homeText(15, .semibold)).foregroundStyle(PN.C.text)
                        if !line.isEmpty { Text(line).font(t.homeText(14)).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true) }
                    }
                    .pageRow()
                }
            }
            .padding(.top, 24)
        }
    }
}

/// The level mark of 10.1: filled (met), half (partly), empty in the neutral tone (not met), dashed (not observed),
/// a gray dash (did not apply). No red.
struct AnalysisLevelMark: View {
    let glyph: CallAnalysisSection.Glyph
    var body: some View {
        ZStack {
            switch glyph {
            case .met:
                Circle().fill(PN.C.text)
            case .partly:
                Circle().strokeBorder(PN.C.text, lineWidth: 1.5)
                Circle().fill(PN.C.text).mask(HStack(spacing: 0) { Rectangle(); Color.clear })
            case .notMet:
                Circle().strokeBorder(PN.C.text3, lineWidth: 1.5)
            case .notObserved:
                Circle().strokeBorder(PN.C.text3, style: StrokeStyle(lineWidth: 1.5, dash: [2, 2]))
            case .na:
                Rectangle().fill(PN.C.text3).frame(width: 9, height: 1.5)
            }
        }
        .frame(width: 12, height: 12)
        .help(L(glyph.labelKey))
        .accessibilityLabel(L(glyph.labelKey))
    }
}
