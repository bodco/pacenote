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
/// CallAnalysisSection (CoreChecks callAnalysisSectionPB15); this view only draws it. The latest run is shown; the
/// switcher, "Analyse again with..." and delete are A9.
struct CallAnalysisSectionView: View {
    let runs: [CallAnalysisRuns.Stored]
    let rules: CallAnalysisPresets.File
    let status: CallAnalysisSection.Text?
    /// A quote's time: the transcript at that line.
    let jump: (String) -> Void
    @ObservedObject private var sm = SalesMethods.shared
    @State private var open = Set<String>()
    @State private var copied = ""
    @Environment(\.pnTheme) private var t

    /// The Sales method's criterion names by their run key ("method.<method>.<key>").
    private var methodNames: [String: String] {
        var m: [String: String] = [:]
        for meth in sm.methods { for c in meth.criteria where !c.name.isEmpty { m["method.\(meth.key).\(c.key)"] = c.name } }
        return m
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if let s = status {
                Text(L(s)).font(t.homeText(14)).foregroundStyle(PN.C.text2)
                    .fixedSize(horizontal: false, vertical: true).padding(.bottom, 16)
            }
            if let run = runs.first {
                let v = CallAnalysisSection.shown(run, rules: rules, lang: L10n.lang, methodNames: methodNames)
                header(v)
                ForEach(v.rows, id: \.key) { r in row(r) }
                ForEach(v.flags, id: \.key) { r in flag(r) }
                highlights(L("analysis.went_well"), v.wentWell, phrase: false)
                highlights(L("analysis.next_time"), v.nextTime, phrase: true)
                Text(L(CallAnalysisSection.sees(policy: nil, run: run, privateCall: false, evidenceQualifies: false)))
                    .font(t.homeText(13)).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true).padding(.top, 20)
            }
        }
        .frame(maxWidth: 760, alignment: .leading)
        .onAppear { if runs.first?.preset == "sales" { sm.load() } }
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
