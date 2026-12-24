import LiveTipsCore
import SwiftUI

/// Settings > AI > Project memory. PB-158 (owner 30.11): one simple line. The switch, then on or off, how many
/// projects are up to date and today's AI use; the projects collapsed, each with a "..." menu (Update now, Delete
/// memory); the rest under Advanced. No ceilings, units or technical choices: the background update is free (vectors
/// on this Mac and the links Pacenote finds itself), an AI reads only a meeting's few documents before its
/// preparation, under a fixed daily allowance Pacenote sets. The texts are LiveTipsCore EvidenceText. Deleting asks
/// inline under the row (PB-158 design review: no alert-style dialog, no red action text).
struct ProjectMemorySection: View {
    @Environment(\.pnTheme) private var t
    @ObservedObject var model: SettingsModel
    @ObservedObject private var service = EvidenceService.shared
    @State private var deleting: Project? = ProjectMemorySection.shotDeleting
    @State private var deletingOrphans = false              // spec section 13.4: orphan stores go only after the PM confirms (inline)
    @State private var projectsOpen = ProjectMemorySection.shotOpen
    @State private var advancedOpen = ProjectMemorySection.shotOpen

    /// PB-158 (design review): the shot harness opens both groups and can show the delete question of one project.
    nonisolated(unsafe) static var shotOpen = false
    nonisolated(unsafe) static var shotDeleting: Project?

    /// 0.28.0 (release): the section and its switch show also with the flag off, so project memory can be turned on
    /// here and back on after it was turned off. PB-158 (owner 01.12): on by default, this switch turns it off.
    static func visible(_ c: AppConfig) -> Bool { true }

    private var prefs: Binding<EvidencePrefs> {
        Binding(get: { model.config.evidencePrefs ?? EvidencePrefs() }, set: { model.config.evidencePrefs = $0 })
    }

    private var route: String { model.config.ai.route(AIChain.evidenceJob) }
    private var on: Bool { EvidenceFlag.on(model.config) }

    private func text(_ l: EvidenceText.Line) -> String { L(l.key, l.vars) }

    /// Today's use, every project and AI together (each project's status carries the same ledger reading).
    private var today: EvidenceText.Today? {
        service.status.values.compactMap { EvidenceText.Today.parse($0["today"]) }.max { $0.share < $1.share }
    }

    private var summary: String {
        let ps = service.projects()
        let done = ps.filter { p in p.evidenceUid.map(service.upToDate) ?? false }.count
        let s = EvidenceText.summary(on: on, upToDate: done, total: ps.count,
                                     today: EvidenceText.today(today, unit: EvidenceText.unit(route: route)))
        var vars = s.line.vars
        if let t = s.today { vars["today"] = text(t) }
        return L(s.line.key, vars)
    }

    var body: some View {
        Section {
            Toggle(L("mem.switch"), isOn: Binding(get: { on },
                                                    set: { v in
                                                        EvidenceFlag.set(&model.config, on: v)
                                                        // PB-53 G3 (spec 7.2): no snapshot outlives a time hides were not recorded
                                                        if !v { EvidenceService.flagTurnedOff() }
                                                        else { EvidenceService.shared.startWorker() }   // 0.28.0: starts without a relaunch
                                                    }))
            Text(summary).font(t.style == .daybook ? t.homeText(14) : PN.sys(12, .semibold)).fixedSize(horizontal: false, vertical: true)
            DaySetFoot(L("mem.help"))
            if on, let missing = service.engineMissing {     // PB-165: one line while the engine program is missing
                Text(L("mem.engineMissing", ["path": (missing as NSString).abbreviatingWithTildeInPath]))
                    .font(PN.Font.caption).foregroundStyle(PN.C.onMe).fixedSize(horizontal: false, vertical: true)
            }
            // owner 24.11: where the text goes stays visible, not under Advanced (never "go to ." for an unknown route)
            if on && prefs.wrappedValue.useAI && (route == "local" || !EvidenceText.provider(route: route).isEmpty) {
                Text(text(EvidenceText.who(route: route))).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if on {
                ForEach(service.projects().filter { p in p.evidenceUid.map { service.running.contains($0) } ?? false }, id: \.slug) { p in
                    Text(L("mem.updating", ["project": p.name,
                                            "pct": EvidenceText.percent((p.evidenceUid.flatMap { service.progress[$0] } ?? 0) * 100)]))
                        .font(PN.Font.caption).foregroundStyle(PN.C.onMe)
                }
                DisclosureGroup(L("mem.projects", ["count": "\(service.projects().count)"]), isExpanded: $projectsOpen) {
                    ForEach(service.projects(), id: \.slug) { p in projectRow(p) }
                }
                DisclosureGroup(L("mem.advanced"), isExpanded: $advancedOpen) { advanced }
            }
        } header: { DaySetHead(L("mem.title"), note: L("mem.help")).settingsAnchor("ai.memory") }
        .onAppear {
            guard !SheetShots.active else { return }        // the shot harness sets the state itself and runs nothing
            service.ensureUIDs()
            service.refreshOrphans()
            for p in service.projects() { service.refreshStatus(p) }
        }
    }

    @ViewBuilder private var advanced: some View {
        Toggle(L("mem.useAI"), isOn: prefs.useAI)
        if !prefs.wrappedValue.useAI {      // when on, the "who reads" line shows above, outside Advanced
            Text(L("mem.useAI.off")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
        }
        if prefs.wrappedValue.useAI {
            Picker(L("mem.route"), selection: Binding(get: { model.config.ai.evidence ?? "" },
                                                      set: { model.config.ai.evidence = $0.isEmpty ? nil : $0 })) {
                Text(L("mem.route.same")).tag("")
                ForEach(AIChain.defaultOrder, id: \.self) { r in      // PB-97: a rejected key cannot be chosen
                    let rej = AIRoute.rejected()
                    Text(AIRoute.name(r) + AIRoute.rejectedNote(r, rej)).tag(r).selectionDisabled(rej[r] != nil)
                }
            }
        }
        Button(prefs.wrappedValue.paused ? L("mem.resume") : L("mem.pause")) { prefs.wrappedValue.paused.toggle() }
        if !service.orphanUIDs.isEmpty {
            HStack {
                Text(L("mem.orphans", ["count": "\(service.orphanUIDs.count)"])).font(PN.Font.caption).foregroundStyle(PN.C.text3)
                Button(L("mem.orphans.delete")) { deletingOrphans = true }.disabled(deletingOrphans)
            }
            if deletingOrphans {
                confirmRow(L("mem.orphans.confirm", ["count": "\(service.orphanUIDs.count)"]), action: L("mem.orphans.delete"),
                           disabled: false, yes: { service.deleteOrphans(); deletingOrphans = false },
                           no: { deletingOrphans = false })
            }
        }
    }

    /// An inline confirmation under the row it belongs to: the question, then a plain button and Cancel.
    @ViewBuilder private func confirmRow(_ question: String, action: String, disabled: Bool,
                                         yes: @escaping () -> Void, no: @escaping () -> Void) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(question).font(PN.Font.caption).fixedSize(horizontal: false, vertical: true)
            HStack {
                Button(action, action: yes).disabled(disabled)
                Button(L("common.cancel"), action: no)
            }
        }
    }

    @ViewBuilder private func projectRow(_ p: Project) -> some View {
        let uid = p.evidenceUid ?? ""
        let st = service.status[uid] ?? [:]
        let running = service.running.contains(uid)
        let when = (st["last_pass"] as? String).flatMap { ISO8601DateFormatter().date(from: $0) }.map { d -> String in
            let f = DateFormatter(); f.dateStyle = .medium; f.timeStyle = .short
            return f.string(from: d)
        }
        HStack(alignment: .top) {
            VStack(alignment: .leading, spacing: 2) {
                Text(p.name).font(PN.sys(13, .semibold))
                Text(text(EvidenceText.project(running: running, progress: service.progress[uid], lastPass: when,
                                               waiting: service.waiting(uid))))
                    .font(PN.Font.caption).foregroundStyle(PN.C.text3)
                if !running, let problem = EvidenceText.problem(lastExtract: st["last_extract"] as? [String: Any],
                                                                 updateFailed: service.failed.contains(uid), now: ShotDemo.now) {
                    Text(text(problem)).font(PN.Font.caption).foregroundStyle(PN.C.onMe).fixedSize(horizontal: false, vertical: true)
                }
                if let b = service.largeStores[uid] {    // PB-165: a store above the size limit
                    Text(L("mem.storeLarge", ["size": EvidenceStoreSize.label(b), "limit": EvidenceStoreSize.label(EvidenceStoreSize.warnBytes)]))
                        .font(PN.Font.caption).foregroundStyle(PN.C.onMe).fixedSize(horizontal: false, vertical: true)
                }
            }
            Spacer()
            AppMenu(name: L("mem.more")) {
                Button(L("mem.updateNow")) { service.updateNow(p) }.disabled(running)
                Button(L("mem.delete")) { deleting = p }.disabled(running)   // not under a running update
            } label: { Image(systemName: "ellipsis.circle") }
                .menuStyle(.borderlessButton).fixedSize().accessibilityLabel(L("mem.more"))
        }
        if deleting?.slug == p.slug {       // an hourly update may start while the question shows: Delete waits for it
            confirmRow(L("mem.delete.confirm", ["project": p.name]), action: L("mem.delete"), disabled: running,
                       yes: { service.delete(p); deleting = nil }, no: { deleting = nil })
        }
    }
}
