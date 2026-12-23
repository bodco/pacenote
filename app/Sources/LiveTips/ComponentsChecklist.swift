import AppKit
import LiveTipsCore
import SwiftUI

/// 0.16.0 (D3): the required parts in three groups people understand, shared by the onboarding's step 5 and
/// Settings > Components. Each group lists the setup.sh steps it is made of; its state comes from SetupModel.
struct RequiredGroup: Identifiable {
    let id: String
    let steps: [String]          // setup.sh steps (state)
    let measured: [String]       // ComponentCatalog.required ids whose sizes add up to the group
    var title: String { L("cl.req.\(id)") }
    var why: String { L("cl.req.\(id).why") }

    static let all = [
        RequiredGroup(id: "speech", steps: ["recorder", "whisper"], measured: ["whisper"]),
        RequiredGroup(id: "search", steps: ["localai"], measured: ["localai"]),
        RequiredGroup(id: "engine", steps: ["python", "core", "venv", "tips", "voices"], measured: ["core", "venv", "voices"]),
    ]

    /// PB-156: mismatch = installed, but the engine is not the running app's version (Settings > Components shows it).
    enum Status { case installed, installing, waiting, failed, checking, mismatch }

    @MainActor private func allStepsOK(_ setup: SetupModel) -> Bool {
        let s = setup.steps.filter { steps.contains($0.id) }
        return !s.isEmpty && s.allSatisfy({ $0.state == .ok })
    }

    /// PB-156: the line explaining a version mismatch, only under the Version mismatch pill (Settings and checklist).
    @MainActor func mismatchLine(_ setup: SetupModel) -> String? {
        AppConfig.Engine.mismatchLine(groupID: id, allStepsOK: allStepsOK(setup), mismatch: setup.engineVersionMismatch,
                                      appVersion: SetupModel.appVersionLabel).map { L($0.key, $0.args) }
    }

    @MainActor func status(_ setup: SetupModel, checking: Bool = false) -> Status {
        let s = setup.steps.filter { steps.contains($0.id) }
        if checking && s.allSatisfy({ $0.state == .unknown }) { return .checking }
        let allOK = allStepsOK(setup)
        if AppConfig.Engine.showsVersionMismatch(groupID: id, allStepsOK: allOK, mismatch: setup.engineVersionMismatch) { return .mismatch }
        if allOK { return .installed }
        if s.contains(where: { $0.state == .failed }) { return .failed }
        if s.contains(where: { $0.state == .installing || $0.state == .checking }) { return .installing }
        return .waiting
    }

    /// The group's size: measured parts, the venv without the optional Python add-ons living in it.
    @MainActor func bytes(_ oc: OptionalComponents) -> Int64? {
        var total: Int64 = 0, any = false
        for id in measured {
            guard var v = oc.sizes[id] else { continue }
            if id == "venv" { v -= (oc.sizes["agent"] ?? 0) + (oc.sizes["link_downloader"] ?? 0) }
            total += max(0, v); any = true
        }
        return any ? total : nil
    }
}

/// A small coloured label: Installed, Installing, Waiting, Failed.
struct ComponentStatePill: View {
    let status: RequiredGroup.Status
    /// PB-9: a Volya chip in the service windows (What to install); Settings > Components keeps its pill until Settings
    /// gets its Volya layout.
    var chip = false
    @Environment(\.pnTheme) private var theme

    var body: some View {
        if chip && theme.style == .volya { volyaBody } else { standardBody }      // PB-9: Volya/VolyaService.swift
    }

    var label: String {
        switch status {
        case .installed: return L("cl.state.installed")
        case .installing: return L("cl.state.installing")
        case .waiting: return L("cl.state.waiting")
        case .failed: return L("cl.state.failed")
        case .checking: return L("cl.state.checking")
        case .mismatch: return L("cl.state.mismatch")
        }
    }

    private var standardBody: some View {
        let c: Color = {
            switch status {
            case .installed: return PN.C.turn
            case .installing: return PN.C.accent
            case .waiting, .mismatch: return PN.C.onMe
            case .failed: return PN.C.danger
            case .checking: return PN.C.text3
            }
        }()
        return Text(label).font(PN.Font.caption.weight(.semibold)).foregroundStyle(c)
            .padding(.horizontal, 8).padding(.vertical, 2)
            .background(c.opacity(0.13), in: RoundedRectangle(cornerRadius: PN.r(6)))
    }
}

/// PB-9 fix round 7: what is ticked and whether it was sent, shared by the list and its action row, so the onboarding
/// can draw the action ("Install N and continue") in its common footer slot while the list scrolls above it.
@MainActor
final class ChecklistChoice: ObservableObject {
    @Published var picked: Set<String> = []
    @Published var submitted = false
    @Published var installingSelection = false

    /// Back on the step: a fresh choice, as when the list owned it (its @State was dropped when the step was left).
    func reset() { picked = []; submitted = false; installingSelection = false }
}

/// The compact add-ons card in What's New (and the full list with its own action row): owns its choice.
struct ComponentsChecklist: View {
    var provider: String
    var compact: Bool
    var done: () -> Void
    @StateObject private var choice = ChecklistChoice()

    static let chosenKey = "addonsChosen"

    init(provider: String = "claude", compact: Bool = false, done: @escaping () -> Void) {
        self.provider = provider; self.compact = compact; self.done = done
    }

    var body: some View {
        ComponentsChecklistList(provider: provider, compact: compact, choice: choice, done: done)
    }
}

/// Onboarding step 5 (with `footerAction`: the action row and the install loader are drawn by the onboarding, in its
/// footer and in the banner above it) and the compact add-ons card in What's New.
struct ComponentsChecklistList: View {
    var provider: String = "claude"
    var compact = false
    @ObservedObject var choice: ChecklistChoice
    /// PB-9 fix round 7: true on the onboarding's install step; the list draws neither its action row nor the loader.
    var footerAction = false
    var done: () -> Void
    @ObservedObject var oc = OptionalComponents.shared
    @ObservedObject var llm = LocalLLM.shared
    @ObservedObject var setup = SetupWindow.model
    @State private var techOpen = false      // PB-207: the technical names under Details
    @Environment(\.pnTheme) private var t

    var offered: [OptionalComponents.Comp] { oc.all }
    var picked: Set<String> { choice.picked }
    var submitted: Bool { choice.submitted }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            if !compact {
                requiredCard
                if !footerAction { SetupLoader(model: setup, problemBlock: true) }
            }
            optionalCard
            if !footerAction {
                ComponentsChecklistAction(provider: provider, compact: compact, choice: choice, done: done)
            }
            if !compact {
                Text(L("cl.later")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
            }
        }
        .onAppear { oc.refresh(); Task { await oc.measureAll() } }
    }

    /// PB-9 fix round 7 (owner 04.12) with PB-207: the size and minutes while a required part is still ahead, the plain
    /// Required heading once all is installed.
    var requiredHead: String {
        let states = RequiredGroup.all.map { $0.status(setup) }
        switch ServiceLayoutRules.requiredHeadKey(busy: setup.busy, anyFailed: states.contains(.failed),
                                                  anyPending: states.contains { [.installing, .waiting, .checking].contains($0) }) {
        case "cl.req.head2":
            return L("cl.req.head2", ["size": ComponentCatalog.format(RequiredGroup.all.reduce(Int64(0)) { $0 + ($1.bytes(oc) ?? $1.measured.reduce(0) { $0 + ComponentCatalog.estimate($1) }) }),
                                      "min": ComponentCatalog.installMinutes])
        default: return L("cmp.required").uppercased()      // the label case of cl.req.head2 and cl.opt.head
        }
    }

    // PB-9 (R6): the two lists are flat blocks (a white card in Volya), not rounded surface cards
    var requiredCard: some View {
        ServiceCard(padding: 0) {
            Text(daySentence(requiredHead)).pnLabel().foregroundStyle(PN.C.text3).frame(minHeight: 30)
            ForEach(RequiredGroup.all) { g in
                Divider()
                HStack(spacing: 12) {
                    Toggle("", isOn: .constant(true)).toggleStyle(.pnCheckbox).labelsHidden().disabled(true)
                        .accessibilityLabel(L("cl.req.a11y", ["name": g.title]))
                    VStack(alignment: .leading, spacing: 1) {
                        HStack(spacing: 4) { Text(g.title); DaySetHint(g.why) }
                        DaySetFoot(g.why, fixed: false).lineLimit(2)
                        if let line = g.mismatchLine(setup) {
                            Text(line)
                                .font(PN.Font.caption).foregroundStyle(PN.C.onMe).fixedSize(horizontal: false, vertical: true)
                        }
                    }
                    Spacer()
                    Text(ComponentCatalog.format(g.bytes(oc) ?? g.measured.reduce(0) { $0 + ComponentCatalog.estimate($1) }))
                        .font(PN.Font.caption).foregroundStyle(PN.C.text3).frame(width: 64, alignment: .trailing)
                    // PB-9: at least 100 pt, wider for a long word (Ukrainian "Встановлюється") instead of clipping it
                    ComponentStatePill(status: g.status(setup), chip: true).fixedSize().frame(minWidth: 100, alignment: .trailing)
                }
                .padding(.vertical, 4)
            }
            Divider()
            HStack(spacing: 8) {
                Image(systemName: "lock").font(PN.sys(11)).foregroundStyle(PN.C.text3).accessibilityHidden(true)
                Text(L("cl.req.locked")).font(PN.Font.caption).foregroundStyle(PN.C.text2)
                Spacer()
            }
            .padding(.vertical, 8)
            // PB-207: the technical names (Python, MLX Whisper, bge-m3) live here, not in the rows above
            DisclosureGroup(L("onboarding.install.details"), isExpanded: $techOpen) {
                VStack(alignment: .leading, spacing: 3) {
                    ForEach(RequiredGroup.all) { g in
                        Text(g.title + ": " + L("cl.tech.\(g.id)")).font(PN.Font.caption).foregroundStyle(PN.C.text2)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    Text(L("cl.time.note")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                }
                .frame(maxWidth: .infinity, alignment: .leading).padding(.top, 4)
            }
            .font(PN.Font.caption).padding(.bottom, 8)
        }
    }

    @ViewBuilder var optionalCard: some View {
        if compact { optionalList } else { ServiceCard(padding: 0) { optionalList } }
    }

    var optionalList: some View {
        VStack(alignment: .leading, spacing: 0) {
            if !compact { Text(daySentence(L("cl.opt.head"))).pnLabel().foregroundStyle(PN.C.text3).frame(minHeight: 30) }
            ForEach(Array(offered.enumerated()), id: \.element.id) { i, c in
                if !compact || i > 0 { Divider() }
                let installed = oc.isInstalled(c.id)
                let allowed = ComponentCatalog.offered(c.id, provider: provider)
                HStack(alignment: .center, spacing: 12) {
                    Toggle(isOn: Binding(get: { installed || picked.contains(c.id) },
                                         set: { if $0 { choice.picked.insert(c.id) } else { choice.picked.remove(c.id) } })) {
                        VStack(alignment: .leading, spacing: 1) {
                            HStack(spacing: 4) { Text(c.title); if !compact { DaySetHint(c.purpose) } }
                            if !compact {
                                if t.style != .daybook { Text(c.purpose).font(PN.Font.caption).foregroundStyle(PN.C.text2).fixedSize(horizontal: false, vertical: true) }
                                Text(installed ? L("comp.installed") : note(c.id, allowed: allowed)).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                        }
                    }
                    .toggleStyle(.pnCheckbox).disabled(installed || !allowed || submitted || (!compact && !setup.allRequiredOK))
                    Spacer()
                    Text(ComponentCatalog.format(oc.sizes[c.id] ?? ComponentCatalog.estimate(c.id)))
                        .font(PN.Font.caption).foregroundStyle(PN.C.text3).frame(width: 64, alignment: .trailing)
                    if case .installing = oc.state(c.id) { ComponentAction(id: c.id) }
                    if submitted, picked.contains(c.id), c.id == "local_model", case .failed = oc.state(c.id) {
                        ComponentAction(id: c.id)
                    }
                }
                .padding(.vertical, compact ? 4 : 6)
                if submitted && picked.contains(c.id) { ComponentStateLine(id: c.id) }
            }
            if picked.contains("local_model") {
                Text(L("download.localOllama")).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                    .fixedSize(horizontal: false, vertical: true).padding(.bottom, 8)
            }
        }
    }

    func note(_ id: String, allowed: Bool) -> String {
        switch id {
        case "local_model": return llm.installed ? L("cl.note.model.ollama") : L("cl.note.model")
        case "agent": return allowed ? L("cl.note.agent") : L("cl.note.agentClaudeOnly")
        default: return L("cl.note.link")
        }
    }
}

/// The action row of the list: what is selected and the button ("Install N and continue", "Continue without
/// extras"). Under the list in What's New; in the onboarding's footer slot on the install step (PB-9 fix round 7).
struct ComponentsChecklistAction: View {
    var provider: String = "claude"
    var compact = false
    @ObservedObject var choice: ChecklistChoice
    var done: () -> Void
    @ObservedObject var oc = OptionalComponents.shared
    @ObservedObject var setup = SetupWindow.model

    var offered: [OptionalComponents.Comp] { oc.all }
    var picked: Set<String> { choice.picked }
    var submitted: Bool { choice.submitted }

    var body: some View {
        HStack(spacing: 12) {
            Text(summaryLine).font(PN.Font.caption).foregroundStyle(PN.C.text2).lineLimit(1)      // one row: the button never moves
            Spacer()
            Button { install() } label: { Text(cta).frame(minWidth: compact ? 160 : 200) }
                .buttonStyle(.pnPrimary).keyboardShortcut(compact ? nil : .defaultAction)
                .disabled(choice.installingSelection || hasDownloads || (oc.duringCall && !chosen.isEmpty) || (!compact && setup.busy))
        }
    }

    var chosen: [String] { offered.map(\.id).filter { picked.contains($0) && !oc.isInstalled($0) } }

    var summaryLine: String {
        let s = ComponentCatalog.summary(picked: submitted ? [] : chosen, sizes: oc.sizes)
        let free = ComponentCatalog.format(DiskSpace.free)
        return s.count == 0 ? L("cl.sum.none", ["free": free])
            : L("cl.sum", ["n": "\(s.count)", "size": ComponentCatalog.format(s.bytes), "free": free])
    }

    var hasDownloads: Bool {
        offered.contains { if case .installing = oc.state($0.id) { return true }; return false }
    }

    var cta: String {
        if !submitted && !chosen.isEmpty { return L("download.installSelected") }
        return submitted ? L("download.continue") : L(compact ? "cl.cta.none.compact" : "cl.cta.none")
    }

    func install() {
        if !submitted && !chosen.isEmpty {
            let ids = chosen
            choice.submitted = true
            UserDefaults.standard.set(true, forKey: ComponentsChecklist.chosenKey)
            UsageLog.log("addons_chosen", ["n": ids.count, "where": compact ? "whatsnew" : "onboarding"])
            choice.installingSelection = true
            let oc = oc, choice = choice
            Task {
                for id in ids { await oc.installAndWait(id) }
                choice.installingSelection = false
            }
            return
        }
        if !submitted {
            UserDefaults.standard.set(true, forKey: ComponentsChecklist.chosenKey)
            UsageLog.log("addons_chosen", ["n": 0, "where": compact ? "whatsnew" : "onboarding"])
        }
        done()
    }
}
