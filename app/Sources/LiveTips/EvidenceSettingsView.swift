import LiveTipsCore
import SwiftUI

/// Settings > AI > Project memory. PB-158 (owner 30.11): one simple line. The switch, then on or off, how many
/// projects are up to date and today's AI use; the projects collapsed, each with a "..." menu (Update now, Delete
/// memory); the rest under Advanced. No ceilings, units or technical choices: the background update is free (vectors
/// on this Mac and the links Pacenote finds itself), an AI reads only a meeting's few documents before its
/// preparation, under a fixed daily allowance Pacenote sets. The texts are LiveTipsCore EvidenceText.
struct ProjectMemorySection: View {
    @ObservedObject var model: SettingsModel
    @ObservedObject private var service = EvidenceService.shared
    @State private var deleting: Project?
    @State private var deletingOrphans = false              // spec section 13.4: orphan stores go only after the PM confirms

    /// 0.28.0 (release): the section and its switch show also with the flag off, so project memory can be turned on
    /// here (turning it on is the consent) and back on after it was turned off.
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
            Text(summary).font(PN.sys(12, .semibold)).fixedSize(horizontal: false, vertical: true)
            Text(L("mem.help")).font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
            if on {
                ForEach(service.projects().filter { p in p.evidenceUid.map { service.running.contains($0) } ?? false }, id: \.slug) { p in
                    Text(L("mem.updating", ["project": p.name,
                                            "pct": EvidenceText.percent((p.evidenceUid.flatMap { service.progress[$0] } ?? 0) * 100)]))
                        .font(PN.Font.caption).foregroundStyle(PN.C.onMe)
                }
                DisclosureGroup(L("mem.projects", ["count": "\(service.projects().count)"])) {
                    ForEach(service.projects(), id: \.slug) { p in projectRow(p) }
                }
                DisclosureGroup(L("mem.advanced")) { advanced }
            }
        } header: { Text(L("mem.title")).settingsAnchor("ai.memory") }
        .onAppear {
            service.ensureUIDs()
            service.refreshOrphans()
            for p in service.projects() { service.refreshStatus(p) }
        }
        .confirmationDialog(L("mem.delete.confirm", ["project": deleting?.name ?? ""]), isPresented: Binding(get: { deleting != nil }, set: { if !$0 { deleting = nil } })) {
            Button(L("mem.delete"), role: .destructive) { if let p = deleting { service.delete(p) }; deleting = nil }
        }
        .confirmationDialog(L("mem.orphans.confirm", ["count": "\(service.orphanUIDs.count)"]), isPresented: $deletingOrphans) {
            Button(L("mem.orphans.delete"), role: .destructive) { service.deleteOrphans(); deletingOrphans = false }
        }
    }

    @ViewBuilder private var advanced: some View {
        Toggle(L("mem.useAI"), isOn: prefs.useAI)
        Text(prefs.wrappedValue.useAI ? text(EvidenceText.who(route: route)) : L("mem.useAI.off"))
            .font(PN.Font.caption).foregroundStyle(PN.C.text3).fixedSize(horizontal: false, vertical: true)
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
                Button(L("mem.orphans.delete")) { deletingOrphans = true }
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
                                                                 updateFailed: service.failed.contains(uid)) {
                    Text(text(problem)).font(PN.Font.caption).foregroundStyle(PN.C.onMe).fixedSize(horizontal: false, vertical: true)
                }
            }
            Spacer()
            Menu {
                Button(L("mem.updateNow")) { service.updateNow(p) }.disabled(running)
                Button(L("mem.delete"), role: .destructive) { deleting = p }.disabled(running)   // not under a running update
            } label: { Image(systemName: "ellipsis.circle") }
                .menuStyle(.borderlessButton).fixedSize().accessibilityLabel(L("mem.more"))
        }
    }
}
