// Volya layout of the notices, the questions and the AI status (PB-77, group 1 of Task 4: boards NoticeAsk, AIStatus;
// handoff spec sections 4, 5 and 8). One model each: NoticeCenter, AskCenter and AIStatusModel keep the state and run the
// actions; these extensions only place them. A notice is a VBanner (error, warning, info: its icon and border, and the
// level's word for VoiceOver), a question is the Ask panel (a panel, its main button the panel primary; End call is never
// red, so a "danger" choice is the panel primary too when it is the only answer besides Cancel, and a quiet panel button
// next to a primary one, as Discard next to Save; spec 4.5), the AI status is a state chip with its popover list.

import SwiftUI
import LiveTipsCore

/// Layout numbers of the Volya notices and AI status (spec 3.6).
enum VN {
    static let panelLimit = 3
    static let recentLimit = 5
}

extension NoticeLevel {
    /// The banner kind of a level (spec 5: VBanner error, warning, info).
    var volyaBanner: VBannerKind {
        switch self {
        case .error: return .error
        case .warning: return .warning
        case .info: return .info
        }
    }
}

/// One notice in the Volya look: the banner with its one action, and Close next to it.
struct VolyaNoticeRow: View {
    let notice: Notice
    var onAction: () -> Void
    var onClose: (() -> Void)?

    var body: some View {
        HStack(alignment: .center, spacing: VM.gap) {
            VBanner(kind: notice.level.volyaBanner, text: notice.text, action: notice.actionTitle.map { VBannerAction($0, run: onAction) })
            if let c = onClose {
                VButton(symbol: "xmark", accessibilityLabel: L("common.close"), kind: .quiet, action: c).help(L("common.close"))
            }
        }
    }
}

extension NoticeBanner {
    /// The newest open notice on top of the window, "+n more" under it.
    @ViewBuilder var volyaBody: some View {
        if let n = center.active.first {
            let more = center.active.count - 1
            VStack(alignment: .leading, spacing: VM.tight) {
                VolyaNoticeRow(notice: n, onAction: { center.perform(n.id) }, onClose: { center.dismiss(n.id) })
                if more > 0 { VolyaCaption(text: L("notice.more", ["n": "\(more)"])) }
            }
            .padding(.horizontal, VH.page).padding(.top, VM.gap)
            .onAppear { center.markShown(n.id) }
            .onChange(of: n.id) { _, id in center.markShown(id) }
        }
    }
}

extension NoticePanelSection {
    /// The menu bar panel's part: the open notices (three at most), then the recent ones behind a disclosure.
    @ViewBuilder var volyaBody: some View {
        let active = center.active, recent = center.recent
        if !active.isEmpty || !recent.isEmpty {
            VStack(alignment: .leading, spacing: VM.gap) {
                ForEach(active.prefix(VN.panelLimit)) { n in
                    VolyaNoticeRow(notice: n, onAction: { center.perform(n.id) }, onClose: { center.dismiss(n.id) })
                }
                if active.count > VN.panelLimit { VolyaCaption(text: L("notice.more", ["n": "\(active.count - VN.panelLimit)"])) }
                if !recent.isEmpty {
                    VButton(L("notice.recent", ["n": "\(recent.count)"]), kind: .quiet, symbol: showRecent ? "chevron.down" : "chevron.right",
                            height: VM.buttonInline) { showRecent.toggle() }
                        .accessibilityAddTraits(.isHeader)
                    if showRecent {
                        ForEach(recent.prefix(VN.recentLimit)) { n in VRow(title: n.text, sub: Self.time(n.at)) }
                        VButton(L("notice.clear"), kind: .link, height: VM.buttonInline) { center.clearRecent() }
                    }
                }
            }
            .padding(.bottom, VM.gap)
            .onChange(of: center.items.count) { _, _ in DispatchQueue.main.async { relayout() } }
            .onChange(of: showRecent) { _, _ in DispatchQueue.main.async { relayout() } }
        }
    }
}

/// One question as the Ask panel: the question, the detail, the choices (Cancel last, Escape answers it).
struct VolyaAskCard: View {
    let ask: Ask

    var body: some View {
        VPanel(decor: false) {
            VTitle(text: ask.title, size: .section)
            if !ask.info.isEmpty { VolyaCaption(text: ask.info) }
            HStack(spacing: VM.gap) {
                Spacer(minLength: 0)
                ForEach(ask.choices, id: \.id) { c in button(c) }
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel(ask.title)
    }

    @ViewBuilder private func button(_ c: Ask.Choice) -> some View {
        let run = { AskCenter.shared.answer(ask.id, c.id) }
        let hasPrimary = ask.choices.contains { $0.role == .primary }
        switch c.role {
        case .cancel: VButton(c.title, kind: .panelSecondary, height: VM.buttonPanel, action: run).keyboardShortcut(.cancelAction)
        case .primary: VButton(c.title, kind: .panelPrimary, height: VM.buttonPanel, action: run)
        case .danger: VButton(c.title, kind: hasPrimary ? .panelSecondary : .panelPrimary, height: VM.buttonPanel, action: run)
        }
    }
}

extension AskBar {
    @ViewBuilder var volyaBody: some View {
        if let a = center.current, center.shows(.window) {
            VolyaAskCard(ask: a).padding(.horizontal, VH.page).padding(.top, VM.gap)
        }
    }
}

extension AskPanelSection {
    @ViewBuilder var volyaBody: some View {
        if let a = center.current, center.shows(.panel) {
            VolyaAskCard(ask: a).padding(.bottom, VM.gap)
        }
    }
}

// MARK: AI status

extension AIStatus.Level {
    /// The chip of a level: out of credit or quota is an error, a warning needs you, otherwise ready.
    var volyaChip: VChipState { self == .out ? .error : self == .warn ? .needs : .ready }
}

/// The state chip of one AI route's row ("limit", "out", "capped" are errors; "near" needs you).
func volyaRouteChip(_ state: String) -> VChipState {
    ["limit", "out", "capped"].contains(state) ? .error : state == "near" ? .needs : .off
}

extension HomeAIStatus {
    /// Home's header: "AI ok" as a state chip; a click opens the list (the popover and the refresh are the view's own).
    var volyaTrigger: some View {
        let word = L(m.level == .out ? "home.ai.out" : m.level == .warn ? "home.ai.warn" : "home.ai.ok")
        return VChip(text: word, kind: .state(m.level.volyaChip)) { open.toggle() }
    }
}

extension AIStatusIcon {
    var volyaTrigger: some View {
        VButton(symbol: AIStatus.symbol(m.level), accessibilityLabel: m.title, kind: .quiet) { open.toggle() }
    }
}

extension AIStatusList {
    /// The popover: the overall state, one row per route with its state chip, what happened lately, Settings.
    var volyaBody: some View {
        VStack(alignment: .leading, spacing: VM.gap) {
            HStack(spacing: VM.gap) {
                VTitle(text: m.title, size: .section)
                Spacer(minLength: VM.gap)
                VChip(text: L(m.level == .out ? "home.ai.out" : m.level == .warn ? "home.ai.warn" : "home.ai.ok"), kind: .state(m.level.volyaChip), small: true)
            }
            if m.rows.isEmpty { VolyaCaption(text: L("ai.status.none")) }
            ForEach(m.rows) { r in
                VStack(alignment: .leading, spacing: VM.tight) {
                    VRow(title: r.name, sub: [r.jobs, r.usage].filter { !$0.isEmpty }.joined(separator: " · ")) {
                        if !r.status.isEmpty { VChip(text: r.status, kind: .state(volyaRouteChip(r.state)), small: true) }
                    }
                    if m.noCredit.contains(r.id) { NoCreditBillingLink(route: r.id) }     // PB-132
                }
            }
            ForEach(m.recent, id: \.self) { VolyaCaption(text: $0) }
            VButton(L("ai.status.settings"), kind: .link, height: VM.buttonInline) { SettingsWindow.show(tab: "ai") }
        }
        .padding(VM.cardPadH)
    }
}

/// A caption line in ink3 (spec 3.5: 12 pt, Inter), the one text piece the Volya screens share beyond the components.
struct VolyaCaption: View {
    let text: String
    @Environment(\.volya) private var v

    var body: some View {
        Text(text).font(v.t.font(.text, VM.caption)).foregroundStyle(v.ink3).fixedSize(horizontal: false, vertical: true)
    }
}
